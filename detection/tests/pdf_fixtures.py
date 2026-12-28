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

from detection.loader import PdfLayoutModelManager

PDF_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pdf"


def fixture_pdf(name):
    return str(PDF_FIXTURES / f"{name}.pdf")


def _pages_of(layout, first, last):
    """*layout* as Docling gives it for pages *first* to *last* alone.

    A paragraph Docling joined across the range's edge is cut back to the
    part inside it, since Docling wouldn't have seen the rest.
    """
    pages = {page for page in layout.pages if first <= page <= last}
    if pages == set(layout.pages):
        return layout
    layout = layout.filter(page_nrs=pages)
    for text in layout.texts:
        inside = [prov for prov in text.prov if prov.page_no in pages]
        if len(inside) < len(text.prov):
            text.text = " ".join(
                text.text[slice(*prov.charspan)] for prov in inside
            )
            text.prov = inside
    return layout


class ReplayedLayoutConverter:
    """Answers convert() with the layout recorded beside the PDF.

    ``converted`` lists each call's path, and ``page_ranges`` its pages.
    """

    def __init__(self):
        self.converted = []
        self.page_ranges = []

    def convert(self, path, page_range):
        from docling_core.types.doc import DoclingDocument

        self.converted.append(path)
        self.page_ranges.append(page_range)
        layout_path = Path(path).with_suffix(".layout.json")
        layout = DoclingDocument.load_from_json(layout_path)
        return SimpleNamespace(
            status=SimpleNamespace(value="success"),
            document=_pages_of(layout, *page_range),
        )


@contextlib.contextmanager
def replayed_layouts(converter=None):
    """Run with Docling replaced by *converter* (a replaying one by default)."""
    converter = converter or ReplayedLayoutConverter()
    PdfLayoutModelManager._instance = None
    try:
        with patch(
            "detection.loader._load_pdf_layout_model", return_value=converter
        ) as load:
            yield converter, load
    finally:
        PdfLayoutModelManager._instance = None
