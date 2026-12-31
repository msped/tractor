"""Checking and reading a highlighted Word file that isn't on local disk."""

import io
import logging
import tempfile
import zipfile
from contextlib import contextmanager

import filetype
from rest_framework.exceptions import ValidationError

from .extraction import HIGHLIGHT_COLOR_TO_LABEL, extract_annotated_text

logger = logging.getLogger(__name__)


def refusal(reason):
    """A 400 that carries *reason* where the frontend looks for it."""
    return ValidationError({"detail": reason})


def check_docx_upload(uploaded_file):
    """
    Refuse *uploaded_file* unless its name and content are a Word file's.

    Only a first check: a zip archive renamed to .docx passes, and is caught
    when its text is read.
    """
    if not uploaded_file.name.lower().endswith(".docx"):
        raise refusal("Only .docx files are supported.")
    header = uploaded_file.read(261)
    uploaded_file.seek(0)
    kind = filetype.guess(header)
    if kind is None or kind.mime != "application/zip":
        raise refusal("File content does not match a valid .docx file.")
    content = uploaded_file.read()
    uploaded_file.seek(0)
    if not zipfile.is_zipfile(io.BytesIO(content)):
        raise refusal("Only .docx files are supported.")


@contextmanager
def docx_on_disk(file):
    """
    The path of a temporary copy of *file*, a Django File: an upload, or one
    open from any storage.
    """
    with tempfile.NamedTemporaryFile(suffix=".docx") as copy:
        for chunk in file.chunks():
            copy.write(chunk)
        copy.flush()
        file.seek(0)
        yield copy.name


def read_highlighted_docx(file):
    """
    The text of *file* and its highlighted (start, end, label) spans, or
    (None, None) when it can't be read as a Word file.

    *file* is a Django File: an upload, or one open from any storage.
    """
    with docx_on_disk(file) as path:
        try:
            return extract_annotated_text(path, HIGHLIGHT_COLOR_TO_LABEL)
        except Exception as e:
            # The type only: the message could quote the document.
            logger.error(
                "Could not read a highlighted Word file: %s", type(e).__name__
            )
            return None, None
