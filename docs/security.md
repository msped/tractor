# Security and Data Protection

This page explains how Tractor protects documents and personal data, what it records, and which parts of security are your responsibility when you deploy it.

Tractor is currently designed for a single team of trusted users inside one organisation. Read [Who can do what](#who-can-do-what) with that in mind.

## At a glance

- **Self-hosted.** Tractor and its AI models run on your own servers, so documents are never sent to an outside AI service.
- **Signed-in access only.** Users sign in with a local account or Microsoft Entra ID, and every API request apart from signing in needs a signed-in user or an API key.
- **Audit log.** Changes, decisions, sign-ins, views and downloads are recorded with the person responsible.
- **Locked disclosures.** A disclosed case can't be changed except through an internal review.
- **Redacted text is removed, not covered.** Disclosure PDFs don't contain the text that was redacted.
- **Retention.** Cases are deleted at their retention date, along with their audit history.

## Where your data is

| Data | Stored in | Leaves your servers? |
|------|-----------|----------------------|
| Uploaded documents and export packages | Media storage: local disk, Amazon S3 or Azure Blob Storage, chosen when you deploy | Only if you choose cloud storage |
| Extracted text, suggestions and decisions | PostgreSQL | Only if you use a managed database service |
| Audit log | PostgreSQL | As above |
| Document text sent to the contextual AI (Gemma) | The Ollama service on the same host | No. Tractor refuses an `OLLAMA_HOST` other than the local host or the bundled `ollama` container |
| AI models | The server's model folder | No |

Tractor contacts outside services only in these cases:

- **Sign-in with Microsoft Entra ID**, if you configure it.
- **Model downloads during setup.** GLiNER and the PDF layout models are downloaded once from HuggingFace, and Gemma is pulled once through Ollama. After that they load from disk.
- **Building the frontend image.** Next.js telemetry is turned off in the image build, so nothing is sent.

## Signing in and sessions

- **Accounts.** An administrator creates local accounts, or users sign in with Microsoft Entra ID if it's configured.
- **Failed sign-ins.** Repeated attempts are throttled to 10 a minute for each client address, to slow down password guessing.
- **Sessions.** An access token lasts 60 minutes and is refreshed automatically. The refresh token lasts 24 hours, is held in an `httpOnly` cookie, and is replaced on every refresh, with the old one blocked. Signing out blocks it too. An access token that has already been issued can't be cancelled, so a copy of one works until it expires.
- **HTTPS.** In production, Tractor turns on the redirect from HTTP to HTTPS, HSTS for one year and secure-only cookies by default. `USE_HTTPS=false` turns all three off, for test deployments served over plain HTTP only.

## Who can do what

Access is currently flat. Every signed-in user can see and work on every case, and there are no per-team or per-case restrictions. Teams are planned once Tractor has proved itself in use (see [ADR-0002](adr/0002-teams-not-modelled-yet.md)). Until then, only give accounts to people who should see all of your cases.

| Every signed-in user can | Administrators can also |
|--------------------------|-------------------------|
| Create, view and change any case, and delete one that [doesn't have to be kept](#retention-and-deletion) | Create and revoke API keys |
| Upload documents and review suggestions | Create and change exemption templates |
| Generate and download export packages | Change export settings and the contextual AI prompt |
| Open and complete internal reviews | Change retention settings and use the Retention Review page |
| | Add and change custom recognizers |
| | Turn automatic acceptance on or off |
| | Change the retention date of a disclosed case |
| | Train models, schedule training and choose the active model |
| | See what's being processed across every case, and why documents failed, on the Processing page |

The Django admin is for superusers only.

### API keys

API keys let another system use Tractor's API.

- A key is stored only as a hash. Its full value is shown once, when it's created.
- A key can have an expiry date and can be revoked at any time. A revoked key stops working immediately.
- Only administrators can create or revoke keys.
- Every key acts as one shared service account, with the same access as a signed-in user. Treat a key like a user's password.

## Protecting what's disclosed

- **Locking.** When a disclosure package is generated, the case's redactions lock. They can be changed again only by opening an [internal review](user-guide/internal-review.md), and every past disclosure is kept.
- **Redacted text isn't in the disclosure PDF.** Disclosure PDFs are built from the document's text, with each redaction left out rather than drawn over. Nothing can be copied or uncovered from under a black bar.
- **Black bars show how long each redaction is.** Each bar is as wide as the text it replaces. The **Remove text** disclosure style doesn't show lengths. See [Disclosure Style](user-guide/settings.md#disclosure-style).
- **Only the `disclosure/` folder is for the recipient.** An export package also contains `unedited/`, the original documents, and `redacted/`, copies with the redacted text highlighted. Never send those folders to the recipient.
- **A person decides every redaction.** Suggestions aren't applied until someone accepts them. An administrator setting can accept every suggestion automatically. It's off by default, and decisions it makes are marked as automatic.

## Audit log

The audit log records:

- changes to cases, documents, redactions, exports, internal reviews, users, API keys, settings, custom recognizers, exemption templates and models
- each redaction in a bulk accept, reject or reset, as its own entry
- sign-ins, failed sign-ins, and views and downloads of documents

Each entry records who did it and when. Superusers can view entries in the Django admin.

It doesn't record:

- **Sign-outs.**
- **Case deletions.** Deleting a case also deletes its audit history, including the record of the deletion. This keeps personal data from outliving its retention period. See [ADR-0006](adr/0006-audit-history-goes-with-its-case.md).
- **Changes to a document's processing status.**

The IP address on an entry comes from a request header that the client can set, so don't rely on it. If the header doesn't hold a valid address, the entry is kept without one.

Entries that aren't about a case, such as sign-ins and settings changes, are kept indefinitely.

## Retention and deletion

- Every case gets a retention date when it's created: 6 years by default, or for a minor, 6 years after their 18th birthday. See [Retention Review](user-guide/retention.md).
- Once the date has passed, the case is deleted, either automatically each day or by an administrator from the Retention Review page. Deleting a case removes its documents, redactions, exports and audit history.
- A case that has been disclosed can't be deleted before its retention date, whatever its status, including while it's under review. One that was never disclosed can be deleted from its own page once its documents have been. It isn't listed on the Retention Review page. Only an administrator can change a disclosed case's retention date, and a case can't be disclosed for the first time unless that date is in the future. See [What can be deleted](user-guide/retention.md#what-can-be-deleted).
- Original uploaded files can also be cleared a set number of days after a case finishes, while its review and exports keep working. This is off by default. See [Original file deletion](running/configuration.md#original-file-deletion).
- Control documents aren't part of a case, so they have no retention date. Each one keeps its file, its text, and its data subject's name and date of birth until an administrator deletes it. The text, name and date of birth are left out of the audit log and of models' scores, but file names aren't. See [Using real documents](user-guide/training.md#using-real-documents).
- Deleted cases stay in your database and file backups until those backups expire. Set your backup retention to match.

## Uploads

- A file's type is checked from its content, not only its extension. Tractor accepts Word (`.docx`) and PDF files, and text pasted into the app.
- Word files are checked for oversized contents before they're opened.
- Files are served only to signed-in users. In production, every request for a file goes through the backend's sign-in check, including files kept in S3 or Azure: the browser is never given a direct link to the storage.

## Your responsibilities when you deploy

Tractor's security also depends on how it's hosted. When you deploy it:

- **Put a TLS terminator in front of it.** nginx serves plain HTTP and listens only on the host's loopback address by default. If you open it to other machines, restrict access with a firewall outside the host, because Docker's published ports bypass `ufw` and `firewalld`. See [Network access](running/deployment.md#network-access).
- **Set strong secrets.** Tractor refuses to start without `SECRET_KEY` and `JWT_SIGNING_KEY`. Set `BETTER_AUTH_SECRET` for the frontend as well. Use long random values, and keep them out of version control.
- **Encrypt data at rest.** Tractor stores documents and database contents as they are, so use encrypted disks, an encrypted managed database, or encrypted cloud storage.
- **Back up the database, the uploaded files and the trained models,** and test restoring them. See [Backups and restore](running/operations.md#backups-and-restore).
- **Treat logs as personal data.** Worker logs include document filenames, which can contain names. Processing errors shown in the app never include document text.
- **Keep Tractor up to date.** Only the latest release gets security fixes.

## Checking dependencies

`make sec-audit` runs every security scan locally:

- `pip-audit` for Python packages
- `npm audit` for JavaScript packages
- Django's deployment checks

## Reporting a vulnerability

See the [Security Policy](reference/security-policy.md).
