"""Reading a control document from an uploaded, highlighted Word file."""

import logging
import tempfile

from detection.extraction import (
    HIGHLIGHT_COLOR_TO_LABEL,
    extract_annotated_text,
)

logger = logging.getLogger(__name__)


class UnreadableDocument(Exception):
    """The file can't be used as a control document. The message says why."""


def read_control_document(uploaded_file):
    """
    The text of *uploaded_file* and its highlights, as [start, end, label].

    A document with no highlights is fine: it shows whether a model marks
    text it should leave alone. Highlights without a letter or digit are left
    out, because there's nothing in them to score.
    """
    with tempfile.NamedTemporaryFile(suffix=".docx") as copy:
        for chunk in uploaded_file.chunks():
            copy.write(chunk)
        copy.flush()
        uploaded_file.seek(0)
        try:
            text, spans = extract_annotated_text(
                copy.name, HIGHLIGHT_COLOR_TO_LABEL
            )
        except Exception as e:
            # The type only: the message could quote the document.
            logger.error(
                "Could not read a control document: %s", type(e).__name__
            )
            text, spans = None, None

    if text is None:
        raise UnreadableDocument("The file couldn't be read as a Word file.")
    if not any(c.isalnum() for c in text):
        raise UnreadableDocument("The file has no text in it.")

    return text, [
        [start, end, label]
        for start, end, label in spans
        if any(c.isalnum() for c in text[start:end])
    ]
