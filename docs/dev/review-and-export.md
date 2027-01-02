# Review and Export

This page covers what happens after detection: how suggestions are grouped for review, how a disclosure is built and locked, internal reviews, and the export font.

## Merged display items

Adjacent or near-adjacent spans of the **same type** (within a 2-character gap by default) are merged into one compound item in the review sidebar. This reduces noise when, for example, a first name and surname are detected as separate spans. A merged item lists all its span IDs and can be split back into individual items from the sidebar.

All merge *rules* live on the backend in `cases/span_merging.py`, the single source of truth for both the review display rule and the export's removal-collapse rule. The review API ships a status-independent `merge_structure` block of pair links (`{a, b, type, joiner, blockers}`). The frontend (`frontend/src/utils/partitionMergeGroups.js`) holds only the partition mechanics: a pair is active when both ends share a review section, no blocker is in that section, and neither member has been isolated or split by the user. Because pairs depend only on span positions and types, accept and reject decisions re-partition locally without a round-trip. Span geometry changes (create, delete, trim) trigger a background revalidation via `GET .../redaction?include=merge_structure`.

## Export

WeasyPrint builds the PDFs from each document's extracted text, leaving redacted text out rather than drawing over it. Each completed export is kept as an `Export` row and captured as a `RedactionSnapshot`, a complete, restorable copy of the case's redactions. `Case.export_file` points to the latest package.

## Disclosure lock

Once a case has any `Export`, human redaction decisions are refused at the `RedactionQuerySet` choke point unless an `InternalReview` is open. System writes (snapshot restore, Data Subject Information propagation, initial processing) are exempt.

## Internal review

Opening a review moves the case to `UNDER_REVIEW` and unlocks its redactions in place. Completing it needs every document to be `COMPLETED`, then re-exports (a new `Export` and snapshot) and re-locks. Abandoning it restores the latest snapshot and re-locks; documents uploaded since the snapshot keep their redactions. See the [Internal Review user guide](../user-guide/internal-review.md).

## Export font

The export font sets the typeface of every PDF WeasyPrint generates. The fonts are a curated list of web-safe choices on the `DocumentExportSettings` singleton in `cases/models.py`.

### How it works

1. `DocumentExportSettings.FontFamily` is a `TextChoices` enum. The database stores the short key (e.g. `arial`), and the model's `font_family_css` property returns the full CSS font stack (e.g. `Arial, sans-serif`).
2. `_generate_pdf_from_document()` in `cases/services.py` reads `export_settings.font_family_css` and puts it in the HTML `<body style="font-family: ...">` tag before passing the HTML to WeasyPrint.
3. `DocumentExportSettingsSerializer` includes `font_family`, so the settings API can read and write it.
4. The frontend's `DocumentExportSettingsCard` shows a MUI `Select` with the same choices.

### Adding a font

1. **Add the choice** to `DocumentExportSettings.FontFamily` in `cases/models.py`:

    ```python
    ROBOTO = "roboto", "Roboto"
    ```

2. **Add the CSS stack** to `DocumentExportSettings._FONT_CSS`:

    ```python
    "roboto": "Roboto, sans-serif",
    ```

    End every stack with a generic family (`serif`, `sans-serif` or `monospace`). For a font that isn't installed, fontconfig's own nearest match can be a monospace font. The stack goes into the body's `style` attribute escaped, so a quoted family such as `"Times New Roman"` is safe.

3. **Install the font in the backend image.** WeasyPrint renders PDFs on the server, through `fontconfig`. The image has only the DejaVu fonts and `fonts-liberation`, which stands in for Arial, Times New Roman and Courier New, and fontconfig quietly substitutes one of those for any font that isn't installed. So install the font in the `Dockerfile`, for example with a system package, and check it resolves with `fc-match "<font name>, <generic family>"` inside the backend container.

4. **Generate the migration** with `make be-makemigrations`, then apply it with `make be-migrate`.

5. **Add a `MenuItem`** to the `Select` in `DocumentExportSettingsCard.js`:

    ```jsx
    <MenuItem value="roboto">Roboto</MenuItem>
    ```

6. Update the Cypress test's `mockSettings` and `defaultSettings` objects, and add a test case if needed.
