# Settings

The **Settings** page, at the bottom of the sidebar, is where Tractor is set up for your organisation. Most of it is for administrators: only they can change export settings, exemption templates, the contextual AI prompt, auto-accept mode and API keys. Any signed-in user can manage custom recognizers.

## Document Export Settings

These settings control the appearance of every PDF produced by an export. They are applied system-wide — there are no per-case or per-document overrides.

Navigate to **Settings** and find the **Document Export Settings** card.

### Header

Text entered in the **Header text** field appears centred in the top margin of every exported page. Leave blank to suppress the header entirely.

### Footer

Text entered in the **Footer text** field appears centred in the bottom margin of every exported page. Leave blank to suppress the footer entirely.

### Watermark

Text entered in the **Watermark text** field is rendered diagonally across the centre of every page in a large, semi-transparent grey font (e.g. `DRAFT`, `SAR`, `RESTRICTED`).

Enable **Include case reference in watermark** to append the case reference to the watermark text automatically (e.g. `SAR 2025-001`). This toggle is disabled when the watermark text field is empty.

### Page Numbers

Enable **Show page numbers** to add "Page X of Y" below the footer text on every page. If no footer text is set, the page number appears on its own.

### Export Font

The **Export font** dropdown controls the typeface used for all body text in exported PDFs. Choose from the following options:

| Option          | Style      |
|-----------------|------------|
| Arial           | Sans-serif |
| Times New Roman | Serif      |
| Courier New     | Monospace  |

The default is **Arial**. The server renders each with Liberation Sans, Serif or Mono, which have the same letter widths as the fonts they replace, so text fits the page as it would in the named font.

### Disclosure Style

The **Disclosure style** dropdown controls how accepted redactions appear in the `disclosure/` PDF inside the export package.

| Option                  | Effect                                                                       |
|-------------------------|------------------------------------------------------------------------------|
| **Black bars**.         | Redacted text is replaced with a solid black rectangle. This is the default. |
| **Remove text ([...])** | Redacted content is removed entirely. Where text has been removed within a sentence or paragraph, a `[...]` marker is inserted in its place. Isolated or fully-redacted blocks are suppressed without a marker to keep the document readable. In tables, consecutive fully-redacted rows become one row with `[...]` in its first cell, and a table with nothing left to show is left out. |

!!! note
    The in-browser document preview always shows colour-highlighted redactions regardless of which disclosure style is selected. The chosen style only takes effect in the exported PDF — you must generate a disclosure package to see the result.

### Saving

Click **Save** to apply changes. The new settings take effect on the next export — previously generated ZIP packages are not retroactively updated.

!!! note
    Only administrators can view and change these settings.

---

## Contextual AI Prompt

The contextual AI (Gemma) model uses a system prompt to understand what kind of information it should identify as potentially disclosable. This prompt can be customised to reflect your organisation's specific disclosure requirements.

Navigate to **Settings** and find the **Contextual AI Prompt** card, then click **Configure**.

The dialog shows a text area containing the current system prompt. Edit it to change the instructions given to the AI on every document it analyses.

### Reset to Default

Click **Reset to default** below the text area to restore the original built-in prompt without saving. This only changes the text in the editor — click **Save** to apply it.

The built-in prompt asks for two kinds of text: Operational Data (internal log entries and their narrative, investigative actions, interview and exhibit details, staff and system identifiers) and information about third parties. Operational Data fills the gaps the other detectors leave, so a prompt that doesn't ask for it gets few suggestions from the contextual AI. After an upgrade, a prompt you saved earlier is kept as it was. Reset to default and save to pick up a newer built-in prompt.

### Saving

Click **Save** to apply the new prompt. The change takes effect on the next document processed — documents already in the queue or previously processed are not affected.

!!! note
    This setting is only visible and editable by administrators.

!!! note
    The Contextual AI Prompt card only appears if Ollama is enabled in your deployment (`OLLAMA_ENABLED=True`). If the card is not visible, the contextual AI stage is disabled.

---

## Review Workflow

The **Review Workflow** card turns **auto-accept mode** on or off. It's off by default.

With it on, every suggestion is accepted as soon as a document finishes processing. Reviewers then read each document and reject or change what shouldn't be redacted, instead of accepting each suggestion one by one. Each auto-accepted decision is recorded as made by auto-accept mode rather than by a person, and they aren't used to train the model.

Click **Configure**, tick or untick **Enable auto-accept mode**, and save. The change applies to documents that finish processing afterwards.

!!! note
    This setting is only visible and editable by administrators.

---

## Custom Recognizers

Custom recognizers let you define organisation-specific patterns that are applied automatically during document processing, alongside the built-in extractors. Any text matching an active recognizer is surfaced as a redaction suggestion in the review panel.

Any signed-in user can add, change and delete custom recognizers.

Navigate to **Settings** and find the **Custom Recognizers** card, then click **Manage**.

### Types of recognizer

| Type | When to use |
|------|-------------|
| **Regex patterns** | Reference formats that follow a predictable structure (e.g. a bespoke crime-numbering scheme or a local identifier format). Each pattern has a name, a regular expression, and a confidence score. |
| **Deny list** | Specific literal strings that must always be flagged (e.g. known officer names or project code-words that do not follow a pattern). |

A single recognizer can only be one type. Choose **Regex patterns** or **Deny list** from the recognizer type dropdown when creating it.

### Entity type

Each recognizer is assigned to one of two categories:

| Entity type          | Effect                                                                                                                                    |
|----------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| **Third-Party PII**  | Matches are treated as third-party personal information, equivalent to an email address or NHS number detected by the built-in extractor. |
| **Operational Data** | Matches are treated as operational references, equivalent to crime reference numbers or collar numbers.                                   |

### Adding a recognizer

1. Click **Add recognizer**.
2. Enter a **name** (required) and an optional **description**.
3. Select the **entity type** and **recognizer type**.
4. Add one or more pattern rows (for regex recognizers) or term rows (for deny-list recognizers).
5. For regex recognizers, use the **Regex tester** widget at the bottom of the form to validate your pattern against sample text before saving.
6. Click **Save**.

### Regex tester

The regex tester sends your pattern and sample text to the server and highlights any matches in real time (with a short debounce delay). If the pattern is invalid, an error message appears inline. Patterns are evaluated server-side — the tester does not apply the regex locally.

### Editing and disabling

- **Edit** — Click the pencil icon next to a recognizer to update its name, description, patterns, or terms.
- **Enable / disable** — Toggle the switch in the **Active** column to suspend a recognizer without deleting it. Disabled recognizers are ignored during extraction; re-enabling takes effect on the next document processed.
- **Delete** — Click the delete icon and confirm the prompt. Deletion is permanent.

### How matches appear

Custom recognizer matches appear in the review panel alongside built-in detections and take the **highest priority** in deduplication (Custom Presidio > SpanCat > built-in Presidio > GLiNER > Gemma). This ensures admin-configured patterns always override the learned models. They are labelled by entity type in the same way as built-in results.

Changes to custom recognizers take effect on the next document processed — documents already reviewed are not retroactively updated.

---

## Exemption Templates

Exemption templates are the bases your organisation withholds **Operational Data** under (e.g. "S.31 - Law Enforcement", "S.42 - Legal Privilege"). Reviewers pick one from a searchable list when they accept Operational Data. Third-Party PII and Data Subject Information never take an exemption.

Only administrators can add, change, deactivate or delete templates.

### Managing Templates

Navigate to **Settings**, find the **Exemption Templates** card and click **Manage**.

- **Adding a template** — Click **Add**, enter a name (required) and an optional description, then click **Save**. Renaming a template in the Django Admin renames it on every redaction that uses it.
- **Trains model** — Each template has a switch that decides whether Operational Data withheld under it teaches the SpanCat model. It is off for every template until you turn it on. Leave it off for exemptions that cover people's details, so the model does not learn that names are operational. A change applies to past redactions as well, from the next training run.
- **Deleting a template** — Click the delete icon next to a template and confirm the prompt. A template that redactions are withheld under cannot be deleted, so they keep their basis: Tractor says how many use it and offers **Deactivate** instead.

!!! note
    A deactivated template drops out of Settings and out of every reviewer's list, but redactions that already use it still show it by name. To reactivate one, use the Django Admin at `/admin/cases/exemptiontemplate/`.

### How Reviewers Use Exemptions

Reviewers choose an exemption from the Accept dropdown on an Operational Data suggestion, and set, change or clear it on any accepted Operational Data card, including manual redactions. See [Exemptions](redaction.md#exemptions) in Redacting Documents.

---

## Retention Review

!!! note
    This section is only visible and accessible to administrators.

Tractor automatically calculates a retention date for every case based on the data subject's age and the configured retention period (`CASE_RETENTION_YEARS`). The Retention Review page and the Auto Case Deletion card let administrators manage what happens when cases approach or pass that date.

### Auto Case Deletion (Settings card)

Navigate to **Settings** and find the **Auto Case Deletion** card. It shows whether automatic daily deletion of overdue cases is currently active:

| Status       | Meaning                                                                                                                   |
|--------------|---------------------------------------------------------------------------------------------------------------------------|
| **Enabled**  | Cases past their retention date are deleted automatically each day by a scheduled background task.                        |
| **Disabled** | No automatic deletion occurs. Administrators must delete overdue cases manually: disclosed ones on the Retention Review page, the rest on their own pages. |

This setting is read-only in the UI: it shows the server's `AUTO_CASE_DELETION_ENABLED` setting. To change it, whoever runs your server changes that setting (see [How retention works](../running/configuration.md#how-retention-works)).

### Retention Review page

When automatic deletion is disabled, administrators review and delete disclosed cases manually from the **Retention Review** page, once they reach their retention date. Cases that were never disclosed are deleted from their own page. See the dedicated [Retention Review](retention.md) guide for a full walkthrough.

---

## API Keys

!!! note
    This section is only visible and accessible to administrators.

API keys allow external services to create cases programmatically via the REST API. Each key authenticates as a system service account so cases have a stable `created_by` attribution regardless of staff changes.

### Managing API Keys

Navigate to **Settings** and find the **API Keys** card.

- **Generating a key** — Click **Manage**, then **Generate Key**. Enter a description that identifies the integration (e.g. `Case management integration`), then click **Generate**. The key is displayed **once** immediately after creation — copy it now, as it cannot be retrieved again.
- **Revoking a key** — Click the delete icon next to a key and confirm the prompt. Revocation is immediate; any integration using that key will receive `401 Unauthorized` responses.

### Using an API Key

Include the key in the `Authorization` header of your HTTP requests:

```json
Authorization: Api-Key <your-key>
```

**Example — creating a case:**

```bash
curl -X POST https://your-tractor-instance/api/cases \
  -H "Authorization: Api-Key <your-key>" \
  -H "Content-Type: application/json" \
  -d '{
    "case_reference": "2025-0001",
    "data_subject_name": "Jane Smith",
    "data_subject_dob": "1985-06-15"
  }'
```

!!! warning
    Treat API keys like passwords. Store them in your integration's secret store (e.g. a CI/CD secrets vault or environment variable), not in source code or plain text files.

API keys can also be managed directly through the Django Admin at `/admin/authentication/apikey/`.
