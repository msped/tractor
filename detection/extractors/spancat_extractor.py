"""
SpanCat-based entity extractor.

Runs a trained spaCy SpanCat model and maps doc.spans["sc"] entries
to the application's internal redaction label scheme (THIRD_PARTY / OPERATIONAL).

Long documents run in pieces. The ngram suggester proposes every span up to
its ceiling, so SpanCat's memory grows in step with what it is given: a
97k-character document needed 12.4GB of GPU memory in one call. A span's
score depends only on its own tokens and a few tokens of context either side
(the encoder's window), so pieces that overlap by more than that give exactly
the spans a single whole-document run would.
"""

_VALID_LABELS = {"THIRD_PARTY", "OPERATIONAL"}

# The suggester ceiling assumed when a model's config doesn't give one, and the
# default for training a new one. Kept out of settings so a training run
# outside Django has the same default.
DEFAULT_MAX_SPAN_TOKENS = 40

# Tokens each piece is responsible for: a span belongs to the piece its first
# token falls in. About 10k characters of typical text.
PIECE_TOKENS = 1500

# Tokens of context either side of what a piece is responsible for. The
# encoder sees four tokens either side (depth 4, window 1); this leaves room
# for a model trained with a deeper or wider encoder.
_CONTEXT_TOKENS = 64

_SPANCAT_PIPE = "spancat"


def _max_span_tokens(nlp):
    """The longest span the model's suggester proposes, read from its config."""
    try:
        return max(nlp.get_pipe_config(_SPANCAT_PIPE)["suggester"]["sizes"])
    except (KeyError, TypeError, ValueError):
        return DEFAULT_MAX_SPAN_TOKENS


def _spans_to_results(spans, char_offset=0):
    results = []
    for span in spans:
        if span.label_ not in _VALID_LABELS:
            continue
        results.append(
            {
                "text": span.text,
                "label": span.label_,
                "start_char": span.start_char + char_offset,
                "end_char": span.end_char + char_offset,
                "entity_type": None,
            }
        )
    return results


def extract_with_spancat(nlp, text, piece_tokens=PIECE_TOKENS):
    """
    Run SpanCat prediction on *text* using the provided spaCy *nlp* pipeline.

    Returns a list of dicts with keys: text, label, start_char, end_char, entity_type.
    Only spans with labels THIRD_PARTY or OPERATIONAL are returned. ``entity_type``
    is always None — SpanCat is trained on the coarse labels alone and has no
    fine-grained type to report.

    Text longer than *piece_tokens* tokens runs one piece at a time (never
    batched, which would bring the whole document's memory back), with
    offsets in the full text.
    """
    tokens = nlp.make_doc(text)
    before = _CONTEXT_TOKENS
    after = _max_span_tokens(nlp) + _CONTEXT_TOKENS

    if len(tokens) <= piece_tokens + after:
        doc = nlp(text)
        return _spans_to_results(doc.spans.get("sc", []))

    labels = list(nlp.get_pipe(_SPANCAT_PIPE).labels)
    keyed = []
    for core_start in range(0, len(tokens), piece_tokens):
        core_end = min(core_start + piece_tokens, len(tokens))
        piece_start = max(core_start - before, 0)
        piece_end = min(core_end + after, len(tokens))

        piece = tokens[piece_start:piece_end]
        doc = nlp(piece.as_doc())

        # Token positions in *doc* are relative to the piece.
        for span in doc.spans.get("sc", []):
            start = span.start + piece_start
            if not core_start <= start < core_end:
                continue
            for result in _spans_to_results([span], piece.start_char):
                order = (len(span), start, labels.index(span.label_))
                keyed.append((order, result))

    # A whole-document run lists spans as the suggester proposed them: every
    # span of one token, then of two, and so on. Deduplication keeps the first
    # of two overlapping spans, so the pieces' spans go back in that order.
    keyed.sort(key=lambda pair: pair[0])
    return [result for _, result in keyed]
