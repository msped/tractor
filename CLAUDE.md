# CLAUDE.md

Tractor is a document redaction app: users upload documents, an NER pipeline suggests redactions, users accept or reject them, then export. Accepted redactions train the SpanCat model.

Django 5.2 + DRF backend (`cases/`, `detection/`, `training/`, `authentication/`, settings in `backend/`); Next.js 15 + MUI v7 frontend in `frontend/`.

## Commands

Run backend and frontend commands through the Makefile (`make help` lists every target). The `be-*` targets wrap the venv and the macOS `DYLD_FALLBACK_LIBRARY_PATH` that WeasyPrint and psycopg2 need. For ad-hoc Python (`manage.py shell`, scripts), copy the `VENV` and `DYLD_LIBS` values from the top of `Makefile`.

## Where things are documented

- **Architecture**: overview in `docs/dev/architecture.md`; NER pipeline, priority order and deduplication in `detection.md`; processing failures and recurring jobs in `processing.md`; training and the training window in `training.md`; span merging, export and disclosure lock in `review-and-export.md`; API endpoints and auth flow in `api.md` (all under `docs/dev/`)
- **Local setup and env vars**: `docs/dev/setup.md`, `.env.example`
- **Production deployment, configuration and operations**: `docs/running/` (`deployment.md`, `configuration.md`, `operations.md`)
- **Writing or debugging tests**: `docs/dev/testing.md`
- **Frontend conventions** (component layout, imports): `frontend/CLAUDE.md`, loaded when working under `frontend/`
