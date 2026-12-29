"""
Working out how well a model did on the control set.

Scored by text, not by exact span: a highlight counts as found as far as the
model marked it, so one marked a word too long isn't both a miss and a
mistake. Only letters and digits count, so spaces and punctuation at the edge
of a highlight make no difference. See ADR-0008.
"""

import hashlib
import json

SCORED_LABEL = "OPERATIONAL"


def count_document(text, highlights, spans):
    """
    The raw counts for one control document. Holds no text.

    *highlights* are its [start, end, label] offsets and *spans* what the
    model marked, as ``extract_with_spancat`` returns them.
    """

    def scored_characters(start, end):
        return {i for i in range(start, end) if text[i].isalnum()}

    marked = set()
    for span in spans:
        if span["label"] == SCORED_LABEL:
            marked |= scored_characters(span["start_char"], span["end_char"])

    highlighted = set()
    highlight_count = missed_count = 0
    for start, end, label in highlights:
        if label != SCORED_LABEL:
            continue
        characters = scored_characters(start, end)
        highlighted |= characters
        highlight_count += 1
        if not characters & marked:
            missed_count += 1

    return {
        "highlighted_characters": len(highlighted),
        "marked_characters": len(marked),
        "correct_characters": len(highlighted & marked),
        "highlights": highlight_count,
        "highlights_missed": missed_count,
    }


def _share_wrong(correct, total):
    """The share of *total* that isn't *correct*, or None if there's no total."""
    return None if total == 0 else 1 - correct / total


def figures(documents):
    """
    The three figures over all the *documents* counted, as one total rather
    than an average of each document's.
    """

    def total(key):
        return sum(document[key] for document in documents)

    correct = total("correct_characters")
    return {
        "missed": _share_wrong(correct, total("highlighted_characters")),
        "highlights_missed": total("highlights_missed"),
        "highlights": total("highlights"),
        "wrongly_marked": _share_wrong(correct, total("marked_characters")),
    }


def fingerprint(contents):
    """
    Identifies a control set by its documents' (text, highlights), in any
    order, or an empty string for an empty set. Names don't matter, so
    deleting a document and uploading it again gives the same one.
    """
    digests = sorted(
        hashlib.sha256(json.dumps([text, highlights]).encode()).hexdigest()
        for text, highlights in contents
    )
    if not digests:
        return ""
    return hashlib.sha256("".join(digests).encode()).hexdigest()
