"""
PDF fixtures and a stand-in for Docling that replays their recorded layouts.

The fixtures and their layouts are built by fixtures/pdf/build_fixtures.py.
Replaying a layout keeps the tests off Docling's models (about 500MB) and the
network, while the text still comes from the real PDF's text layer.
"""

import contextlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from training.loader import PdfLayoutModelManager

PDF_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pdf"


def fixture_pdf(name):
    return str(PDF_FIXTURES / f"{name}.pdf")


class ReplayedLayoutConverter:
    """Answers convert() with the layout recorded beside the PDF."""

    def __init__(self):
        self.converted = []

    def convert(self, path):
        from docling_core.types.doc import DoclingDocument

        self.converted.append(path)
        layout_path = Path(path).with_suffix(".layout.json")
        return SimpleNamespace(
            status=SimpleNamespace(value="success"),
            document=DoclingDocument.load_from_json(layout_path),
        )


@contextlib.contextmanager
def replayed_layouts(converter=None):
    """Run with Docling replaced by *converter* (a replaying one by default)."""
    converter = converter or ReplayedLayoutConverter()
    PdfLayoutModelManager._instance = None
    try:
        with patch(
            "training.loader._load_pdf_layout_model", return_value=converter
        ) as load:
            yield converter, load
    finally:
        PdfLayoutModelManager._instance = None
