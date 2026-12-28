# Testing

Run the suites through the Makefile: `make be-test`, `make be-test-cov` (90% threshold), `make fe-cy-run`, `make fe-cy-test` (80% threshold).

## Backend

Tests live in `{app}/tests/`, one module per layer: `test_models.py`, `test_views.py`, `test_services.py`, `test_serializers.py`. Use freezegun for time.

### Network

Test classes mix in `NetworkBlockerMixin` so no test can reach the network. A test that hangs or fails with a blocked-socket error is reaching for a model download or an external service — mock the loader rather than lifting the block.

### Uploaded files

The test runner (`backend/runner.py`) points `MEDIA_ROOT` at a temporary folder for the whole run and removes it at the end, so a test can save uploads without setting or clearing a folder of its own. All tests share the folder, so a name another test has used gets a suffix: read a saved file's name from its field instead of assuming it. `--parallel` isn't supported: on a Mac its worker processes don't get the temporary folder.

### Training runs

A test class that calls `train_model()` mixes in `TrainingRunMixin` (`training/tests/test_tasks.py`), so the run's model folder goes in a temporary folder instead of the real `nlp_models/`.

### Heavy NLP imports stay lazy

GLiNER, Presidio, pandas and Docling are imported inside the functions that use them, never at module level. Importing pandas' C extensions while freezegun is active crashes the test run. Ruff enforces this (`TID253` in `ruff.toml`).

### Where to mock

Patch a function at the module that defines it, not where it is imported:

| To stub out | Patch |
| --- | --- |
| GLiNER model load | `detection.loader._load_gliner_model` (not `GLiNER.from_pretrained`) |
| SpanCat model load | `detection.loader._load_spancat_model` |
| GLiNER extraction | `detection.extractors.gliner_extractor.extract_with_gliner` |
| SpanCat extraction | `detection.extractors.spancat_extractor.extract_with_spancat` |
| Presidio engines | `presidio_analyzer.AnalyzerEngine` and `presidio_analyzer.nlp_engine.NlpEngineProvider` |
| Docling (PDF layout) | `detection.loader._load_pdf_layout_model`, or use `replayed_layouts()` (below) |

### PDF fixtures

`detection/tests/fixtures/pdf/` holds synthetic PDFs, built from HTML with WeasyPrint, each with the layout Docling found in it (`<name>.layout.json`). Wrap a test in `replayed_layouts()` from `detection/tests/pdf_fixtures.py` and Docling is replaced by a converter that returns the recorded layout, or the part of it for the pages asked for. The text still comes from the real PDF's text layer. This keeps CI off Docling's models (about 500MB) and the network.

`RealLayoutDetectionTests` runs the real Docling on a few fixtures, whole and a page at a time, and checks it still matches the recordings. It's skipped where the models aren't downloaded, as in CI. If it fails after upgrading Docling or WeasyPrint, rebuild the fixtures with `python detection/tests/fixtures/pdf/build_fixtures.py`. New fixtures go in that script; every name and number in them is invented.

## Frontend

Cypress component tests sit beside each component as `ComponentName.cy.js`.

`cy.type()` reads `{...}` as a key sequence. Type a literal brace as `{{`, so the regex `\d{4}` is written `'\\d{{4}}'`.
