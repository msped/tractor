"""Reading a control document from an uploaded, highlighted Word file."""

from detection.uploads import read_highlighted_docx


class UnreadableDocument(Exception):
    """The file can't be used as a control document. The message says why."""


def read_control_document(uploaded_file):
    """
    The text of *uploaded_file* and its highlights, as [start, end, label].

    A document with no highlights is fine: it shows whether a model marks
    text it should leave alone. Highlights without a letter or digit are left
    out, because there's nothing in them to score.
    """
    text, spans = read_highlighted_docx(uploaded_file)
    if text is None:
        raise UnreadableDocument("The file couldn't be read as a Word file.")
    if not any(c.isalnum() for c in text):
        raise UnreadableDocument("The file has no text in it.")

    return text, [
        [start, end, label]
        for start, end, label in spans
        if any(c.isalnum() for c in text[start:end])
    ]
