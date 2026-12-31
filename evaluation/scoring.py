"""
Working out how well a model, and Tractor as a whole, did on the control set.

Scored by text, not by exact span: a highlight counts as found as far as the
model marked it, so one marked a word too long isn't both a miss and a
mistake. Only letters and digits count, so spaces and punctuation at the edge
of a highlight make no difference. See ADR-0008.
"""

import hashlib
import json

SCORED_LABEL = "OPERATIONAL"

# Highlight labels the whole process is scored on, each on its own.
WHOLE_PROCESS_LABELS = {
    "operational": "OPERATIONAL",
    "third_party": "THIRD_PARTY",
}


def _characters(text, start, end):
    """The offsets of the letters and digits in text[start:end]."""
    return {i for i in range(start, end) if text[i].isalnum()}


def count_document(text, highlights, spans):
    """
    The raw counts for one control document. Holds no text.

    *highlights* are its [start, end, label] offsets and *spans* what the
    model marked, as ``extract_with_spancat`` returns them.
    """
    marked = set()
    for span in spans:
        if span["label"] == SCORED_LABEL:
            marked |= _characters(text, span["start_char"], span["end_char"])

    highlighted, highlight_count, missed_count = _count_highlights(
        text, highlights, SCORED_LABEL, marked
    )
    return {
        "highlighted_characters": len(highlighted),
        "marked_characters": len(marked),
        "correct_characters": len(highlighted & marked),
        "highlights": highlight_count,
        "highlights_missed": missed_count,
    }


def _count_highlights(text, highlights, label, found):
    """
    The characters highlighted as *label*, how many such highlights there are,
    and how many have nothing in *found*.
    """
    each = [
        _characters(text, start, end)
        for start, end, highlight_label in highlights
        if highlight_label == label
    ]
    return (
        set().union(*each),
        len(each),
        sum(1 for characters in each if not characters & found),
    )


def count_whole_process(text, highlights, suggested, disclosed):
    """
    The raw counts for one control document put through the whole process, for
    each kind of highlight. Holds no text.

    *suggested* and *disclosed* are as ``whole_process.suggest`` returns them.
    Text put down as the data subject's would be disclosed, so it isn't
    suggested, even inside a wider suggestion. Highlighted text counts as
    found whichever type it's suggested as, because either way it would be
    withheld.
    """

    def covered(spans):
        return set().union(
            *(_characters(text, start, end) for start, end, *_ in spans)
        )

    shown = covered(disclosed)
    withheld = covered(suggested) - shown
    highlighted_at_all = covered(highlights)

    counts = {}
    for key, label in WHOLE_PROCESS_LABELS.items():
        highlighted, highlight_count, missed_count = _count_highlights(
            text, highlights, label, withheld
        )
        as_this_type = covered(s for s in suggested if s[2] == label) - shown
        counts[key] = {
            "highlighted_characters": len(highlighted),
            "found_characters": len(highlighted & withheld),
            "highlights": highlight_count,
            "highlights_missed": missed_count,
            "suggested_characters": len(as_this_type),
            "correct_characters": len(as_this_type & highlighted_at_all),
        }
    return counts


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


def whole_process_figures(documents):
    """
    The three figures for each kind of highlight, over the
    ``count_whole_process`` counts of all the *documents*.
    """

    def three_figures(key):
        def total(count):
            return sum(document[key][count] for document in documents)

        return {
            "missed": _share_wrong(
                total("found_characters"), total("highlighted_characters")
            ),
            "highlights_missed": total("highlights_missed"),
            "highlights": total("highlights"),
            "wrongly_marked": _share_wrong(
                total("correct_characters"), total("suggested_characters")
            ),
        }

    return {key: three_figures(key) for key in WHOLE_PROCESS_LABELS}


def fingerprint(contents):
    """
    Identifies a control set by its documents' (text, highlights), in any
    order, or an empty string for an empty set. Names don't matter, so
    deleting a document and uploading it again gives the same one.
    """
    return _identify(contents)


def whole_process_fingerprint(contents, recognizers, gliner_model):
    """
    Identifies everything the whole process's figures depend on besides the
    model: the documents' (text, highlights, data subject's name and date of
    birth), in any order, the custom recognizers and the GLiNER model. An
    empty string for an empty set.
    """
    return _identify(contents, recognizers, gliner_model)


def _identify(contents, *others):
    digests = sorted(
        hashlib.sha256(
            json.dumps(list(content), default=str).encode()
        ).hexdigest()
        for content in contents
    )
    if not digests:
        return ""
    return hashlib.sha256("".join([*digests, *others]).encode()).hexdigest()
