"""Checks on a highlighted Word file before it's stored."""

import io
import zipfile

import filetype
from rest_framework.exceptions import ValidationError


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
