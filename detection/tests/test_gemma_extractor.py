import threading
import time
from unittest.mock import MagicMock, call, patch

import requests
from django.db import connection
from django.test import TestCase, override_settings

from detection.extractors.gemma_extractor import (
    _SLOT_LOCK_NAMESPACE,
    _acquire_slot,
    _chunk_text,
    _find_phrase_in_chunk,
    _release_slot,
    extract_with_gemma,
)
from detection.issues import IssueKind
from detection.models import LLMPromptSettings
from training.tests.base import NetworkBlockerMixin


class GemmaExtractorTests(NetworkBlockerMixin, TestCase):
    def test_returns_empty_when_ollama_disabled(self):
        with override_settings(OLLAMA_ENABLED=None):
            result = extract_with_gemma("Some text.", "John Doe")
        self.assertEqual(result, [])

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_returns_spans_with_correct_offsets(self, mock_post):
        mock_post.return_value.json.return_value = {
            "message": {
                "content": {
                    "redactions": [
                        {
                            "text": "PC Smith",
                            "reason": "Third-party officer",
                            "redaction_type": "OP_DATA",
                        }
                    ]
                }
            }
        }
        text = "The officer PC Smith attended the scene."
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            result = extract_with_gemma(text, "Jane Doe")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["text"], "PC Smith")
        self.assertEqual(result[0]["start_char"], text.index("PC Smith"))
        self.assertEqual(
            result[0]["end_char"], text.index("PC Smith") + len("PC Smith")
        )
        self.assertEqual(result[0]["label"], "OPERATIONAL")
        self.assertEqual(result[0]["source"], "LLM")
        # The prompt asks only for a coarse redaction type, so there is no
        # fine-grained label to carry — but the key is present regardless.
        self.assertIsNone(result[0]["entity_type"])

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_duplicate_phrase_produces_two_spans(self, mock_post):
        mock_post.return_value.json.return_value = {
            "message": {
                "content": {
                    "redactions": [
                        {
                            "text": "PC Smith",
                            "reason": "Third-party officer",
                            "redaction_type": "OP_DATA",
                        }
                    ]
                }
            }
        }
        text = "PC Smith spoke to PC Smith again."
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            result = extract_with_gemma(text, "Jane Doe")

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["start_char"], 0)
        self.assertEqual(result[1]["start_char"], text.index("PC Smith", 1))

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_connection_error_returns_empty_and_logs_warning(self, mock_post):
        mock_post.side_effect = ConnectionError("Ollama unavailable")
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            with self.assertLogs(
                "detection.extractors.gemma_extractor", level="WARNING"
            ) as cm:
                result = extract_with_gemma("Some text.", "Jane Doe")

        self.assertEqual(result, [])
        self.assertTrue(
            any("Gemma extractor failed" in line for line in cm.output)
        )

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_phrase_not_in_document_logs_warning(self, mock_post):
        mock_post.return_value.json.return_value = {
            "message": {
                "content": {
                    "redactions": [
                        {
                            "text": "phrase not in doc",
                            "reason": "test",
                            "redaction_type": "PII",
                        }
                    ]
                }
            }
        }
        mock_post.return_value.raise_for_status = lambda: None
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            with self.assertLogs(
                "detection.extractors.gemma_extractor", level="WARNING"
            ) as cm:
                result = extract_with_gemma(
                    "Completely different text.", "Jane Doe"
                )

        self.assertEqual(result, [])
        self.assertTrue(
            any("not found in chunk" in line for line in cm.output)
        )
        # The phrase is document text, and the worker log isn't a place for
        # it: production logs outlive a case's retention.
        self.assertFalse(
            any("phrase not in doc" in line for line in cm.output)
        )
        self.assertTrue(any("17 characters" in line for line in cm.output))

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_custom_prompt_is_sent_to_ollama(self, mock_post):
        mock_post.return_value.json.return_value = {
            "message": {"content": {"redactions": []}}
        }
        LLMPromptSettings.objects.create(
            pk=1, system_prompt="custom instructions"
        )
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            extract_with_gemma("Some text.", "Jane Doe")

        call_body = mock_post.call_args[1]["json"]
        system_message = next(
            m for m in call_body["messages"] if m["role"] == "system"
        )
        self.assertEqual(system_message["content"], "custom instructions")

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_labels_resolve_to_the_redaction_type_gemma_chose(self, mock_post):
        """Gemma answers in redaction types (OP_DATA / PII); the pipeline and
        resolution speak detector labels. An unmapped label falls back to
        Third-Party PII, which once turned every Gemma operational span into
        a PII suggestion."""
        from cases.models import Redaction
        from cases.resolution import ENTITY_LABEL_TO_REDACTION_TYPE

        mock_post.return_value.json.return_value = {
            "message": {
                "content": {
                    "redactions": [
                        {
                            "text": "Op",
                            "reason": "r",
                            "redaction_type": "OP_DATA",
                        },
                        {"text": "Tp", "reason": "r", "redaction_type": "PII"},
                    ]
                }
            }
        }
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            result = extract_with_gemma("Op and Tp.", "Jane Doe")

        by_text = {span["text"]: span["label"] for span in result}
        self.assertEqual(
            ENTITY_LABEL_TO_REDACTION_TYPE.get(by_text["Op"]),
            Redaction.RedactionType.OPERATIONAL_DATA,
        )
        self.assertEqual(
            ENTITY_LABEL_TO_REDACTION_TYPE.get(by_text["Tp"]),
            Redaction.RedactionType.THIRD_PARTY_PII,
        )

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_context_length_is_sent_to_ollama(self, mock_post):
        # Without it Ollama falls back to its own default (often 4096), which
        # a thinking model's reasoning alone can exhaust.
        mock_post.return_value.json.return_value = {
            "message": {"content": {"redactions": []}}
        }
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
            OLLAMA_NUM_CTX=12345,
        ):
            extract_with_gemma("Some text.", "Jane Doe")

        call_body = mock_post.call_args[1]["json"]
        self.assertEqual(call_body["options"]["num_ctx"], 12345)

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_read_timeout_comes_from_settings(self, mock_post):
        mock_post.return_value.json.return_value = {
            "message": {"content": {"redactions": []}}
        }
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
            OLLAMA_TIMEOUT=321,
        ):
            extract_with_gemma("Some text.", "Jane Doe")

        connect, read = mock_post.call_args[1]["timeout"]
        self.assertEqual(read, 321)

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_read_timeout_points_at_the_gpu_before_the_setting(
        self, mock_post
    ):
        # A container that has lost its GPU times out too, and raising the
        # timeout would only hide that behind slow documents.
        mock_post.side_effect = requests.exceptions.ReadTimeout("slow")
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            with self.assertLogs(
                "detection.extractors.gemma_extractor", level="ERROR"
            ) as cm:
                result = extract_with_gemma("Some text.", "Jane Doe")

        self.assertEqual(result, [])
        (line,) = cm.output
        self.assertIn("ollama ps", line)
        self.assertIn("OLLAMA_TIMEOUT", line)
        self.assertLess(line.index("ollama ps"), line.index("OLLAMA_TIMEOUT"))

    def _cut_off_reply(self, mock_post, content):
        mock_post.return_value.json.return_value = {
            "message": {"content": content},
            "done_reason": "length",
        }
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            with self.assertLogs(
                "detection.extractors.gemma_extractor", level="ERROR"
            ) as cm:
                result = extract_with_gemma("Some text.", "Jane Doe")
        return result, cm.output

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_reply_cut_off_while_thinking_is_reported(self, mock_post):
        result, logs = self._cut_off_reply(mock_post, "")

        self.assertEqual(result, [])
        self.assertTrue(any("OLLAMA_NUM_CTX" in line for line in logs))

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_reply_cut_off_mid_json_is_reported_as_context_limit(
        self, mock_post
    ):
        result, logs = self._cut_off_reply(
            mock_post, '{"redactions": [{"text": "PC Sm'
        )

        self.assertEqual(result, [])
        self.assertTrue(any("OLLAMA_NUM_CTX" in line for line in logs))

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_empty_reply_is_logged_not_treated_as_no_findings(self, mock_post):
        # With a JSON schema, "nothing to redact" is {"redactions": []};
        # empty content means the model produced no answer at all.
        mock_post.return_value.json.return_value = {
            "message": {"content": ""},
            "done_reason": "stop",
        }
        with override_settings(
            OLLAMA_ENABLED="true",
            OLLAMA_HOST="http://ollama:11434",
            OLLAMA_MODEL="gemma4:e4b",
        ):
            with self.assertLogs(
                "detection.extractors.gemma_extractor", level="WARNING"
            ) as cm:
                result = extract_with_gemma("Some text.", "Jane Doe")

        self.assertEqual(result, [])
        self.assertTrue(any("empty reply" in line for line in cm.output))


class ChunkTextTests(TestCase):
    def test_short_text_returned_as_single_chunk(self):
        text = "Short text."
        chunks = _chunk_text(text, chunk_size=100, overlap=10)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0], (text, 0))

    def test_long_text_splits_into_multiple_chunks(self):
        text = "a" * 500
        chunks = _chunk_text(text, chunk_size=200, overlap=50)
        self.assertGreater(len(chunks), 1)

    def test_chunk_offsets_are_correct(self):
        text = "a" * 500
        chunks = _chunk_text(text, chunk_size=200, overlap=50)
        step = 200 - 50
        for i, (_chunk, offset) in enumerate(chunks):
            self.assertEqual(offset, i * step)

    def test_overlap_region_present_in_consecutive_chunks(self):
        text = "abcdefghij"  # 10 chars
        chunks = _chunk_text(text, chunk_size=6, overlap=2)
        # chunk 0: text[0:6], chunk 1: text[4:10]
        self.assertEqual(chunks[0][0], "abcdef")
        self.assertEqual(chunks[1][0], "efghij")
        self.assertEqual(chunks[1][1], 4)


class GemmaChunkingTests(NetworkBlockerMixin, TestCase):
    OLLAMA_SETTINGS = {
        "OLLAMA_ENABLED": "true",
        "OLLAMA_HOST": "http://ollama:11434",
        "OLLAMA_MODEL": "gemma4:e4b",
    }

    def _ollama_response(self, redactions):
        mock = type("R", (), {})()
        mock.json = lambda: {
            "message": {"content": {"redactions": redactions}}
        }
        mock.raise_for_status = lambda: None
        return mock

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_large_document_sends_multiple_requests(self, mock_post):
        mock_post.return_value = self._ollama_response([])
        text = "x" * 5000
        with override_settings(
            **self.OLLAMA_SETTINGS,
            OLLAMA_CHUNK_SIZE=2000,
            OLLAMA_CHUNK_OVERLAP=100,
        ):
            extract_with_gemma(text, "Jane Doe")
        self.assertGreater(mock_post.call_count, 1)

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_spans_from_all_chunks_are_returned(self, mock_post):
        # First chunk returns entity at position 10; second chunk returns entity at position 10
        # within that chunk (which maps to a later absolute position).
        chunk_size = 50
        overlap = 10
        # Build text: 'A' * 50 + 'B' * 50 = 100 chars; two chunks with overlap
        text = "A" * chunk_size + "B" * chunk_size

        def side_effect(*args, **kwargs):
            user_msg = kwargs["json"]["messages"][1]["content"]
            if "AAAAAAAAAA" in user_msg:
                return self._ollama_response(
                    [
                        {
                            "text": "AAAAAAAAAA",
                            "reason": "r",
                            "redaction_type": "PII",
                        }
                    ]
                )
            return self._ollama_response(
                [
                    {
                        "text": "BBBBBBBBBB",
                        "reason": "r",
                        "redaction_type": "PII",
                    }
                ]
            )

        mock_post.side_effect = side_effect
        with override_settings(
            **self.OLLAMA_SETTINGS,
            OLLAMA_CHUNK_SIZE=chunk_size,
            OLLAMA_CHUNK_OVERLAP=overlap,
        ):
            results = extract_with_gemma(text, "Jane Doe")

        labels = {r["text"][:1] for r in results}
        self.assertIn("A", labels)
        self.assertIn("B", labels)

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_overlap_does_not_produce_duplicate_spans(self, mock_post):
        # Entity sits in the overlap region — both chunks return it but result should appear once.
        chunk_size = 20
        overlap = 10
        text = "x" * 10 + "ENTITY" + "x" * 10  # ENTITY at position 10–16

        mock_post.return_value = self._ollama_response(
            [{"text": "ENTITY", "reason": "r", "redaction_type": "PII"}]
        )
        with override_settings(
            **self.OLLAMA_SETTINGS,
            OLLAMA_CHUNK_SIZE=chunk_size,
            OLLAMA_CHUNK_OVERLAP=overlap,
        ):
            results = extract_with_gemma(text, "Jane Doe")

        entity_spans = [r for r in results if r["text"] == "ENTITY"]
        positions = {(r["start_char"], r["end_char"]) for r in entity_spans}
        self.assertEqual(len(positions), 1)

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_single_chunk_document_unaffected(self, mock_post):
        mock_post.return_value = self._ollama_response(
            [{"text": "PC Smith", "reason": "r", "redaction_type": "OP_DATA"}]
        )
        text = "The officer PC Smith attended."
        with override_settings(
            **self.OLLAMA_SETTINGS,
            OLLAMA_CHUNK_SIZE=4000,
            OLLAMA_CHUNK_OVERLAP=200,
        ):
            results = extract_with_gemma(text, "Jane Doe")

        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["start_char"], text.index("PC Smith"))

    def _three_chunks(self, is_cancelled):
        with override_settings(
            **self.OLLAMA_SETTINGS,
            OLLAMA_CHUNK_SIZE=20,
            OLLAMA_CHUNK_OVERLAP=0,
        ):
            return extract_with_gemma(
                "x" * 60, "Jane Doe", is_cancelled=is_cancelled
            )

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_cancel_skips_the_remaining_chunks(self, mock_post):
        mock_post.return_value = self._ollama_response([])
        checks = iter([False, True])

        with self.assertLogs(
            "detection.extractors.gemma_extractor", level="INFO"
        ) as logs:
            self._three_chunks(lambda: next(checks))

        self.assertEqual(mock_post.call_count, 1)
        self.assertTrue(
            any("remaining 2 of 3 chunks" in line for line in logs.output)
        )

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_run_cancelled_before_gemma_sends_nothing(self, mock_post):
        result = self._three_chunks(lambda: True)

        mock_post.assert_not_called()
        self.assertEqual(result, [])

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_run_not_cancelled_sends_every_chunk(self, mock_post):
        mock_post.return_value = self._ollama_response([])

        self._three_chunks(lambda: False)

        self.assertEqual(mock_post.call_count, 3)

    def _logged_three_chunks(self, **kwargs):
        with (
            override_settings(
                **self.OLLAMA_SETTINGS,
                OLLAMA_CHUNK_SIZE=20,
                OLLAMA_CHUNK_OVERLAP=0,
            ),
            self.assertLogs(
                "detection.extractors.gemma_extractor", level="INFO"
            ) as logs,
        ):
            extract_with_gemma("x" * 60, "Jane Doe", **kwargs)
        return [line.split(":", 2)[2] for line in logs.output]

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_each_chunk_and_the_total_are_logged_by_document(self, mock_post):
        mock_post.return_value = self._ollama_response([])

        lines = self._logged_three_chunks(document_name="log.docx")

        self.assertEqual(len(lines), 4)
        for n, line in enumerate(lines[:3], start=1):
            self.assertRegex(
                line,
                rf"^Gemma: log.docx — chunk {n}/3 done in .*s, 0 suggestions$",
            )
        self.assertRegex(
            lines[3],
            r"^Gemma: log.docx — 3 chunks in .*s \(.*s waiting\), 0 lost$",
        )

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_a_lost_chunk_is_counted(self, mock_post):
        mock_post.side_effect = [
            self._ollama_response([]),
            requests.exceptions.ReadTimeout(),
            self._ollama_response([]),
        ]

        lines = self._logged_three_chunks()

        self.assertTrue(
            any("Gemma: document — chunk 2/3 lost after" in x for x in lines)
        )
        self.assertTrue(lines[-1].endswith(", 1 lost"))

    def _reported(self, replies, **kwargs):
        """What a three-chunk document whose requests get *replies* reports."""
        on_issue = MagicMock()
        with patch(
            "detection.extractors.gemma_extractor.requests.post",
            side_effect=replies,
        ):
            self._logged_three_chunks(on_issue=on_issue, **kwargs)
        return on_issue.mock_calls

    def test_lost_chunks_are_reported_with_how_many(self):
        fine = self._ollama_response([])
        timed_out = requests.exceptions.ReadTimeout()
        failed = RuntimeError("secret")

        for label, replies, lost in (
            ("one", [fine, timed_out, fine], 1),
            ("every one", [failed, timed_out, failed], 3),
        ):
            with self.subTest(label):
                self.assertEqual(
                    self._reported(replies),
                    [
                        call(
                            IssueKind.CONTEXTUAL_AI_INCOMPLETE,
                            lost=lost,
                            total=3,
                        )
                    ],
                )

    def test_nothing_is_reported_when_no_chunk_is_lost(self):
        fine = self._ollama_response([])

        self.assertEqual(self._reported([fine] * 3), [])

    @override_settings(OLLAMA_ENABLED=False)
    def test_nothing_is_reported_when_it_is_turned_off(self):
        on_issue = MagicMock()

        extract_with_gemma("x" * 60, "Jane Doe", on_issue=on_issue)

        on_issue.assert_not_called()

    @patch("detection.extractors.gemma_extractor._release_slot")
    @patch(
        "detection.extractors.gemma_extractor._acquire_slot",
        side_effect=[(0, 0.4), (0, 2.5), (0, 0.0)],
    )
    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_only_a_wait_of_a_second_or_more_is_logged(self, mock_post, *_):
        mock_post.return_value = self._ollama_response([])

        lines = self._logged_three_chunks(document_name="log.docx")

        waits = [x for x in lines if "waited" in x]
        self.assertEqual(
            waits, ["Gemma: log.docx — chunk 2/3 waited 2.5s for Ollama"]
        )
        self.assertIn("(2.9s waiting)", lines[-1])


class FindPhraseInChunkTests(TestCase):
    def test_exact_match_returns_correct_offsets(self):
        chunk = "The officer PC Smith attended."
        result = _find_phrase_in_chunk("PC Smith", chunk)
        self.assertEqual(result, [(12, 20)])

    def test_multiple_exact_matches_returned(self):
        chunk = "PC Smith spoke to PC Smith again."
        result = _find_phrase_in_chunk("PC Smith", chunk)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0], (0, 8))
        self.assertEqual(result[1], (18, 26))

    def test_case_difference_falls_back_to_normalised(self):
        chunk = "The officer PC Smith attended."
        # Gemma returned lowercase version
        result = _find_phrase_in_chunk("pc smith", chunk)
        self.assertEqual(len(result), 1)
        orig_start, orig_end = result[0]
        self.assertEqual(chunk[orig_start:orig_end], "PC Smith")

    def test_extra_whitespace_falls_back_to_normalised(self):
        chunk = "The name is John   Doe here."
        # Gemma collapsed the whitespace
        result = _find_phrase_in_chunk("John Doe", chunk)
        self.assertEqual(len(result), 1)
        orig_start, orig_end = result[0]
        self.assertEqual(chunk[orig_start:orig_end], "John   Doe")

    def test_genuinely_absent_phrase_returns_empty(self):
        chunk = "Nothing relevant here."
        result = _find_phrase_in_chunk("PC Smith", chunk)
        self.assertEqual(result, [])

    def test_exact_match_skips_normalised_path(self):
        # Phrase exists exactly — result must use exact positions (no normalised offset shift)
        chunk = "abc DEF ghi"
        result = _find_phrase_in_chunk("DEF", chunk)
        self.assertEqual(result, [(4, 7)])


class FindPhraseNormalisedIntegrationTests(NetworkBlockerMixin, TestCase):
    OLLAMA_SETTINGS = {
        "OLLAMA_ENABLED": "true",
        "OLLAMA_HOST": "http://ollama:11434",
        "OLLAMA_MODEL": "gemma4:e4b",
    }

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_case_difference_entity_included_with_original_text(
        self, mock_post
    ):
        mock_post.return_value.json.return_value = {
            "message": {
                "content": {
                    "redactions": [
                        {
                            "text": "pc smith",  # lowercase — differs from document
                            "reason": "Third-party officer",
                            "redaction_type": "OP_DATA",
                        }
                    ]
                }
            }
        }
        mock_post.return_value.raise_for_status = lambda: None
        text = "The officer PC Smith attended the scene."
        with override_settings(**self.OLLAMA_SETTINGS):
            result = extract_with_gemma(text, "Jane Doe")

        self.assertEqual(len(result), 1)
        # Offsets must point to the original document text
        span = result[0]
        self.assertEqual(
            text[span["start_char"] : span["end_char"]], "PC Smith"
        )
        self.assertEqual(span["label"], "OPERATIONAL")
        self.assertEqual(span["source"], "LLM")

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_whitespace_difference_entity_included_with_original_text(
        self, mock_post
    ):
        mock_post.return_value.json.return_value = {
            "message": {
                "content": {
                    "redactions": [
                        {
                            "text": "John Doe",  # single space — document has three
                            "reason": "Data subject",
                            "redaction_type": "PII",
                        }
                    ]
                }
            }
        }
        mock_post.return_value.raise_for_status = lambda: None
        text = "Relating to John   Doe and his case."
        with override_settings(**self.OLLAMA_SETTINGS):
            result = extract_with_gemma(text, "Jane Doe")

        self.assertEqual(len(result), 1)
        span = result[0]
        self.assertEqual(
            text[span["start_char"] : span["end_char"]], "John   Doe"
        )


class _OtherWorker:
    """Holds a Gemma slot on its own connection, as another worker would."""

    def __init__(self, slot=0):
        self.slot = slot
        self._held = threading.Event()
        self._release = threading.Event()
        self._thread = threading.Thread(target=self._run)

    def _run(self):
        from django.db import connection as thread_connection

        try:
            with thread_connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_lock(%s, %s)",
                    [_SLOT_LOCK_NAMESPACE, self.slot],
                )
            self._held.set()
            self._release.wait(timeout=10)
            with thread_connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_unlock(%s, %s)",
                    [_SLOT_LOCK_NAMESPACE, self.slot],
                )
        finally:
            thread_connection.close()

    def release(self):
        self._release.set()
        self._thread.join(timeout=10)

    def __enter__(self):
        self._thread.start()
        self._held.wait(timeout=10)
        return self

    def __exit__(self, *exc):
        self.release()


@override_settings(
    OLLAMA_ENABLED="true",
    OLLAMA_HOST="http://ollama:11434",
    OLLAMA_MODEL="gemma4:e4b",
    OLLAMA_MAX_CONCURRENT=1,
)
@patch("detection.extractors.gemma_extractor._SLOT_WAIT_SECONDS", 0.05)
class GemmaSlotTests(NetworkBlockerMixin, TestCase):
    """Workers take turns at Ollama rather than queueing inside it."""

    def _reply(self):
        reply = type("R", (), {})()
        reply.json = lambda: {"message": {"content": {"redactions": []}}}
        reply.raise_for_status = lambda: None
        return reply

    def _gemma_locks_held(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_locks "
                "WHERE locktype = 'advisory' AND classid = %s",
                [_SLOT_LOCK_NAMESPACE],
            )
            return cursor.fetchone()[0]

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_chunk_waits_while_another_worker_holds_the_slot(self, mock_post):
        events = []

        def send(*args, **kwargs):
            events.append("sent")
            return self._reply()

        mock_post.side_effect = send

        with _OtherWorker() as other:
            polls = iter(range(100))

            def is_cancelled():
                # The first call is the check before the chunk; later calls
                # come from waiting for the slot.
                if next(polls) == 3:
                    events.append("other worker done")
                    other.release()
                return False

            extract_with_gemma(
                "Some text.", "Jane Doe", is_cancelled=is_cancelled
            )

        self.assertEqual(events, ["other worker done", "sent"])

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_cancel_while_waiting_sends_nothing(self, mock_post):
        checks = iter([False, False, True])

        with (
            _OtherWorker(),
            self.assertLogs(
                "detection.extractors.gemma_extractor", level="INFO"
            ) as logs,
        ):
            result = extract_with_gemma(
                "Some text.", "Jane Doe", is_cancelled=lambda: next(checks)
            )

        mock_post.assert_not_called()
        self.assertEqual(result, [])
        self.assertTrue(
            any("remaining 1 of 1 chunks" in line for line in logs.output)
        )

    @override_settings(OLLAMA_MAX_CONCURRENT=2)
    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_a_free_second_slot_is_used_without_waiting(self, mock_post):
        mock_post.return_value = self._reply()
        # Waiting would check for a cancel, and this run then stops.
        checks = iter([False, True])

        with _OtherWorker(slot=0):
            extract_with_gemma(
                "Some text.", "Jane Doe", is_cancelled=lambda: next(checks)
            )

        mock_post.assert_called_once()

    def _wait_for_a_queued_worker(self):
        for _ in range(500):
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM pg_locks WHERE locktype = "
                    "'advisory' AND classid = %s AND NOT granted",
                    [_SLOT_LOCK_NAMESPACE],
                )
                if cursor.fetchone()[0]:
                    return
            time.sleep(0.01)
        self.fail("the other worker never queued for the slot")

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_a_waiting_worker_goes_before_the_one_that_just_finished(
        self, mock_post
    ):
        # Polling for the slot let the worker that had just released it take
        # it straight back, so one document held Ollama for its whole run.
        events = []

        def other_worker():
            from django.db import connection as thread_connection

            try:
                slot, _waited = _acquire_slot()
                events.append("other worker's chunk")
                _release_slot(slot)
            finally:
                thread_connection.close()

        other = threading.Thread(target=other_worker)

        sent = iter(["chunk 1", "chunk 2"])

        def send(*args, **kwargs):
            events.append(next(sent))
            if events == ["chunk 1"]:
                # Another worker queues while this one's first chunk runs.
                other.start()
                self._wait_for_a_queued_worker()
            return self._reply()

        mock_post.side_effect = send
        with override_settings(OLLAMA_CHUNK_SIZE=20, OLLAMA_CHUNK_OVERLAP=0):
            extract_with_gemma("x" * 40, "Jane Doe")
        other.join(timeout=10)

        self.assertEqual(
            events, ["chunk 1", "other worker's chunk", "chunk 2"]
        )

    @patch("detection.extractors.gemma_extractor.requests.post")
    def test_slot_is_released_after_each_chunk(self, mock_post):
        mock_post.return_value = self._reply()

        extract_with_gemma("Some text.", "Jane Doe")

        self.assertEqual(self._gemma_locks_held(), 0)

    @patch(
        "detection.extractors.gemma_extractor._call_ollama",
        side_effect=RuntimeError("boom"),
    )
    def test_slot_is_released_when_a_chunk_raises(self, _mock_call):
        with self.assertRaises(RuntimeError):
            extract_with_gemma("Some text.", "Jane Doe")

        self.assertEqual(self._gemma_locks_held(), 0)
