from unittest.mock import MagicMock

import spacy
from django.test import TestCase

from training.tests.base import NetworkBlockerMixin

from ..extractors.spancat_extractor import extract_with_spancat


def _make_span(text, label, start_char, end_char):
    span = MagicMock()
    span.text = text
    span.label_ = label
    span.start_char = start_char
    span.end_char = end_char
    return span


def _make_nlp(spans):
    """Return a mock spaCy nlp pipeline whose doc.spans["sc"] yields *spans*."""
    doc = MagicMock()
    doc.spans.get.return_value = spans
    nlp = MagicMock()
    nlp.return_value = doc
    return nlp


class ExtractWithSpanCatTests(NetworkBlockerMixin, TestCase):
    def test_third_party_span_returned(self):
        span = _make_span("John Smith", "THIRD_PARTY", 0, 10)
        nlp = _make_nlp([span])
        results = extract_with_spancat(nlp, "John Smith was here.")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["label"], "THIRD_PARTY")
        self.assertEqual(results[0]["text"], "John Smith")
        self.assertEqual(results[0]["start_char"], 0)
        self.assertEqual(results[0]["end_char"], 10)

    def test_operational_span_returned(self):
        span = _make_span("attended the scene at night", "OPERATIONAL", 10, 37)
        nlp = _make_nlp([span])
        results = extract_with_spancat(
            nlp, "Officers attended the scene at night."
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["label"], "OPERATIONAL")

    def test_mixed_labels_both_returned(self):
        spans = [
            _make_span("John Doe", "THIRD_PARTY", 0, 8),
            _make_span("attended the scene", "OPERATIONAL", 15, 33),
        ]
        nlp = _make_nlp(spans)
        results = extract_with_spancat(
            nlp, "John Doe was seen attending the scene."
        )
        self.assertEqual(len(results), 2)
        labels = {r["label"] for r in results}
        self.assertIn("THIRD_PARTY", labels)
        self.assertIn("OPERATIONAL", labels)

    def test_unknown_label_is_skipped(self):
        span = _make_span("something", "UNKNOWN_LABEL", 0, 9)
        nlp = _make_nlp([span])
        results = extract_with_spancat(nlp, "something here")
        self.assertEqual(results, [])

    def test_empty_spans(self):
        nlp = _make_nlp([])
        results = extract_with_spancat(nlp, "no entities here")
        self.assertEqual(results, [])

    def test_no_sc_key_returns_empty(self):
        """If doc.spans has no 'sc' key, get() returns None-like; handle gracefully."""
        doc = MagicMock()
        doc.spans.get.return_value = []
        nlp = MagicMock()
        nlp.return_value = doc
        results = extract_with_spancat(nlp, "some text")
        self.assertEqual(results, [])

    def test_calls_nlp_with_text(self):
        nlp = _make_nlp([])
        extract_with_spancat(nlp, "test document text")
        nlp.assert_called_once_with("test document text")

    def test_result_keys_present(self):
        span = _make_span("Jane Doe", "THIRD_PARTY", 5, 13)
        nlp = _make_nlp([span])
        results = extract_with_spancat(nlp, "Name: Jane Doe")
        self.assertIn("text", results[0])
        self.assertIn("label", results[0])
        self.assertIn("start_char", results[0])
        self.assertIn("end_char", results[0])
        self.assertIn("entity_type", results[0])

    def test_entity_type_is_none(self):
        """
        SpanCat is trained on the coarse labels alone, so it has no
        fine-grained type to report — but it must still carry the key so
        downstream consumers can read it uniformly across extractors.
        """
        spans = [
            _make_span("Jane Doe", "THIRD_PARTY", 0, 8),
            _make_span("attended the scene", "OPERATIONAL", 9, 27),
        ]
        nlp = _make_nlp(spans)
        results = extract_with_spancat(nlp, "Jane Doe attended the scene")
        self.assertEqual([r["entity_type"] for r in results], [None, None])


_SENTENCE = (
    "Officer Jane Doe attended the scene at night and spoke to "
    "John Smith about the incident on Mill Lane.\n"
)


def _make_random_spancat():
    """
    A real, untrained SpanCat pipeline with fixed random weights.

    Its scores scatter either side of the threshold, so a piece that loses
    context or offsets would change which spans come back. The encoder sees
    four tokens either side, as the deployed model's does.
    """
    spacy.util.fix_random_seed(0)
    nlp = spacy.blank("en")
    spancat = nlp.add_pipe(
        "spancat",
        config={
            "suggester": {
                "@misc": "spacy.ngram_suggester.v1",
                "sizes": [1, 2, 3, 4, 5],
            }
        },
    )
    spancat.add_label("THIRD_PARTY")
    spancat.add_label("OPERATIONAL")
    nlp.initialize()
    return nlp


class _RecordingPipeline:
    """Passes calls through to *nlp*, noting how many tokens each call saw."""

    def __init__(self, nlp):
        self._nlp = nlp
        self.call_lengths = []

    def __call__(self, text_or_doc):
        doc = self._nlp(text_or_doc)
        self.call_lengths.append(len(doc))
        return doc

    def __getattr__(self, name):
        return getattr(self._nlp, name)


class LongDocumentTests(NetworkBlockerMixin, TestCase):
    """
    SpanCat's memory grows with the length of what it is given, so long
    documents are run in pieces — and the pieces must agree with a single
    whole-document run.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.nlp = _make_random_spancat()
        # Varied text so neighbouring pieces don't see identical context.
        cls.text = "".join(
            _SENTENCE.replace("Jane", f"Jane{i}") for i in range(40)
        )

    def _whole(self):
        return extract_with_spancat(self.nlp, self.text, piece_tokens=10**6)

    def test_pieces_give_the_same_spans_as_one_whole_run(self):
        whole = self._whole()
        pieced = extract_with_spancat(self.nlp, self.text, piece_tokens=25)

        self.assertGreater(len(whole), 100)
        self.assertEqual(pieced, whole)

    def test_no_single_run_sees_the_whole_document(self):
        """Memory follows the largest single call, so each must stay small."""
        recording = _RecordingPipeline(self.nlp)
        document_tokens = len(self.nlp.make_doc(self.text))

        extract_with_spancat(recording, self.text, piece_tokens=25)

        self.assertGreater(len(recording.call_lengths), 1)
        self.assertLess(max(recording.call_lengths), document_tokens / 3)
