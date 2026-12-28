"""
Management command to download the models Tractor uses.

- GLiNER (GLINER_MODEL), from HuggingFace into nlp_models/.
- Docling's layout model (DOCLING_MODEL), which finds a PDF's headings,
  paragraphs and tables, and its table model, which finds each table's rows,
  columns and cells. From HuggingFace into nlp_models/docling/.
- The contextual AI model (OLLAMA_MODEL), if OLLAMA_ENABLED is on. The Ollama
  server at OLLAMA_HOST pulls it into its own storage.

Run once during setup. After it, GLiNER and Docling's models load from the
local copies, with no network requests. Without it, each is fetched the first
time a document needs it.

A model that's already downloaded is skipped, so the command is safe to run on
every start (scripts/entrypoint.sh does). An option downloads a different model
from the one set, which is used once its setting is changed to match.

Usage:
    python manage.py download_models
    python manage.py download_models --gliner=urchade/gliner_large-v2.1
    python manage.py download_models --ollama=gemma3:1b
    python manage.py download_models \\
        --docling=docling-project/docling-layout-egret-large
"""

import json
import os
import shutil
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from detection.extractors.gemma_extractor import validated_ollama_url
from detection.loader import (
    DOCLING_TABLE_MODEL,
    PDF_LAYOUT_MODELS_PATH,
    docling_folder,
    docling_layout_spec,
    gliner_local_path,
)

# Ollama reports progress as it downloads, but can go quiet while it checks
# the finished file, which is several GB.
_PULL_TIMEOUT = (10, 600)  # (connect, read)


class Command(BaseCommand):
    help = (
        "Download every model Tractor uses. Models already downloaded are "
        "skipped."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--gliner",
            metavar="NAME",
            help="HuggingFace ID of a GLiNER model to download instead of "
            "GLINER_MODEL.",
        )
        parser.add_argument(
            "--docling",
            metavar="NAME",
            help="HuggingFace ID of a Docling layout model to download "
            "instead of DOCLING_MODEL.",
        )
        ollama = parser.add_mutually_exclusive_group()
        ollama.add_argument(
            "--ollama",
            metavar="NAME",
            help="Model to pull into Ollama instead of OLLAMA_MODEL, even if "
            "OLLAMA_ENABLED is off.",
        )
        ollama.add_argument(
            "--no-ollama",
            action="store_true",
            help="Leave out the Ollama model.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Download again even if a model is already there.",
        )

    def handle(self, *args, **options):
        force = options["force"]

        gliner = options["gliner"] or settings.GLINER_MODEL
        self._download_gliner(gliner, force)
        self._say_how_to_use("GLINER_MODEL", gliner)

        docling = options["docling"] or settings.DOCLING_MODEL
        self._download_docling(docling, force)
        self._say_how_to_use("DOCLING_MODEL", docling)

        # Last, so that Ollama being down doesn't stop the others.
        if options["no_ollama"]:
            return
        ollama = options["ollama"] or settings.OLLAMA_MODEL
        if not options["ollama"] and not settings.OLLAMA_ENABLED:
            self.stdout.write(f"Skipped {ollama}: OLLAMA_ENABLED is off")
            return
        self._pull_ollama(ollama, force)
        self._say_how_to_use("OLLAMA_MODEL", ollama)

    def _say_how_to_use(self, setting, name):
        if name != getattr(settings, setting):
            self.stdout.write(f"To use {name}, set {setting}={name} in .env.")

    def _download_gliner(self, model_id, force):
        def download(folder):
            from gliner import GLiNER

            model = GLiNER.from_pretrained(model_id, force_download=force)
            model.save_pretrained(folder)

        self._download_to_folder(
            f"GLiNER model {model_id}",
            gliner_local_path(model_id),
            download,
            force,
        )

    def _download_docling(self, model_id, force):
        def download_layout(folder):
            from docling.models.stages.layout.layout_model import LayoutModel

            LayoutModel.download_models(
                local_dir=Path(folder),
                force=force,
                layout_model_config=docling_layout_spec(model_id),
            )

        def download_tables(folder):
            from docling.models.stages.table_structure.table_structure_model import (  # noqa: E501
                TableStructureModel,
            )

            TableStructureModel.download_models(
                local_dir=Path(folder), force=force
            )

        for label, name, download in (
            ("layout", model_id, download_layout),
            ("table", DOCLING_TABLE_MODEL, download_tables),
        ):
            self._download_to_folder(
                f"Docling {label} model {name}",
                os.path.join(PDF_LAYOUT_MODELS_PATH, docling_folder(name)),
                download,
                force,
            )

    def _download_to_folder(self, label, path, download, force):
        """Run *download* into a folder beside *path*, then move it to *path*.

        So a folder at *path* always holds a finished download: one that was
        interrupted is not skipped next time, and a failed --force leaves the
        old copy in place.
        """
        if os.path.isdir(path) and not force:
            self.stdout.write(f"Skipped {label}: already in {path}")
            return

        self.stdout.write(f"Downloading {label}. This may take a few minutes.")
        partial = f"{path}.partial"
        os.makedirs(partial, exist_ok=True)
        download(partial)
        if os.path.isdir(path):
            shutil.rmtree(path)
        os.rename(partial, path)
        self.stdout.write(self.style.SUCCESS(f"Saved to {path}"))

    def _pull_ollama(self, model, force):
        try:
            if not force and self._ollama_has(model):
                self.stdout.write(f"Skipped {model}: already in Ollama")
                return
            self.stdout.write(
                f"Pulling {model} into Ollama. This may take a few minutes."
            )
            self._ollama_pull(model)
        except requests.RequestException as exc:
            raise CommandError(
                f"Request to Ollama at {settings.OLLAMA_HOST} failed: {exc}"
            ) from exc
        except ValueError as exc:  # an OLLAMA_HOST that isn't allowed
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Pulled {model}"))

    def _ollama_has(self, model):
        response = requests.get(
            validated_ollama_url("/api/tags"), timeout=(10, 30)
        )
        response.raise_for_status()
        # Ollama lists a model pulled without a tag as name:latest.
        name = model if ":" in model else f"{model}:latest"
        return name in {entry["name"] for entry in response.json()["models"]}

    def _ollama_pull(self, model):
        """Pull *model*, writing each new step Ollama reports.

        Ollama answers 200 before it starts, so a failure, such as a model
        that doesn't exist, comes as an error line in the reply.
        """
        status = None
        with requests.post(
            validated_ollama_url("/api/pull"),
            json={"model": model},
            stream=True,
            timeout=_PULL_TIMEOUT,
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                update = json.loads(line)
                if "error" in update:
                    raise CommandError(
                        f"Ollama couldn't pull {model}: {update['error']}"
                    )
                if update.get("status") == status:
                    continue
                status = update.get("status")
                megabytes = update.get("total", 0) / 1e6
                size = f" ({megabytes:,.0f}MB)" if megabytes >= 1 else ""
                self.stdout.write(f"  {status}{size}")
        if status != "success":
            raise CommandError(
                f"Ollama stopped before it finished pulling {model}"
            )
