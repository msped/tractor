"""
Management command to download the models Docling uses to find a PDF's layout:
its layout model (headings, paragraphs, tables) and its table-structure model
(rows, columns and cells). They are saved to nlp_models/docling/.

Run once during setup, like download_model. After it, PDFs are read entirely
from the local copy, with no network requests. Without it, Docling downloads
the models into its own cache the first time a PDF is processed.

Usage:
    python manage.py download_pdf_layout_models
"""

from pathlib import Path

from django.core.management.base import BaseCommand

from training.loader import PDF_LAYOUT_MODELS_PATH


class Command(BaseCommand):
    help = "Download Docling's PDF layout and table-structure models to nlp_models/docling/."

    def handle(self, *args, **options):
        from docling.utils.model_downloader import download_models

        self.stdout.write("Downloading the PDF layout models (about 500MB)...")
        download_models(
            output_dir=Path(PDF_LAYOUT_MODELS_PATH),
            with_layout=True,
            with_tableformer=True,
            # Everything else Docling can use is off in this app: no OCR, no
            # picture, code or formula models.
            with_code_formula=False,
            with_picture_classifier=False,
            with_rapidocr=False,
            with_easyocr=False,
        )
        self.stdout.write(
            self.style.SUCCESS(f"Saved to {PDF_LAYOUT_MODELS_PATH}")
        )
