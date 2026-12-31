"""
What Tractor as a whole would suggest for a control document.

Runs the same code as a document in a case, with the model being scored in
place of the active one. Two things are left out. The contextual AI's answers
can vary between runs, and a control set has to give the same answer each
time. Anything that comes from a case or a reviewer (earlier decisions,
corrections, automatic acceptance) has nothing to come from here.
"""

from cases.models import Redaction
from cases.resolution import find_buried_identity, resolve_spans
from detection.pipeline import build_default_pipeline
from detection.services import extract_entities_from_text
from detection.uploads import docx_on_disk

_HIGHLIGHT_LABELS = {
    Redaction.RedactionType.OPERATIONAL_DATA: "OPERATIONAL",
    Redaction.RedactionType.THIRD_PARTY_PII: "THIRD_PARTY",
}


class TextChanged(Exception):
    """A document's text isn't what was read from its file at upload."""


def suggest(document, spancat_nlp, presidio_snapshot):
    """
    ``(suggested, disclosed)`` for a control *document* with a data subject.

    *suggested* is what would be suggested for redaction, as [start, end,
    label] with the labels its highlights use. *disclosed* is the [start, end]
    of everything put down as the data subject's, accepted or waiting for a
    reviewer to confirm. It can be inside a suggestion.
    """
    pipeline = build_default_pipeline(
        document.data_subject_name,
        document.data_subject_dob,
        spancat_nlp=spancat_nlp,
        presidio_snapshot=presidio_snapshot,
        contextual_ai=False,
    )
    with (
        document.original_file.open("rb") as original,
        docx_on_disk(original) as path,
    ):
        text, spans, tables, structure = extract_entities_from_text(
            path, pipeline=pipeline
        )
    # The highlights are offsets into the text read at upload.
    if text != document.extracted_text:
        raise TextChanged

    # A control document holds its data subject under the same names as a case.
    resolutions = resolve_spans(
        spans,
        document,
        extracted_text=text,
        structure=structure,
        tables=tables,
    )
    suggested, disclosed = [], []
    for span, resolution in zip(spans, resolutions, strict=True):
        bounds = [span["start_char"], span["end_char"]]
        if resolution.is_data_subject:
            disclosed.append(bounds)
        else:
            label = _HIGHLIGHT_LABELS[resolution.redaction_type]
            suggested.append([*bounds, label])
    buried = find_buried_identity(
        text, document, [(start, end) for start, end, _ in suggested]
    )
    return suggested, disclosed + [list(bounds) for bounds in buried]
