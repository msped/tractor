import json
import logging
import re
import time
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.db import OperationalError, connection, transaction

from detection.issues import IssueKind
from detection.models import LLMPromptSettings

logger = logging.getLogger(__name__)

# Ollama works through OLLAMA_NUM_PARALLEL requests at a time and queues the
# rest, and the read timeout counted that queue time: with four workers
# processing at once, chunks timed out while still waiting their turn. So the
# workers take turns here instead. A chunk is sent only while its worker holds
# one of OLLAMA_MAX_CONCURRENT Postgres advisory locks, and the timeout starts
# then. An advisory lock is a number Postgres hands to one connection at a
# time; nothing in the database is locked, and a crashed worker's lock goes
# with its connection.
_SLOT_LOCK_NAMESPACE = 0x47454D  # "GEM"
# How long one wait in Postgres's lock queue lasts before the worker checks
# whether its run was cancelled and queues again.
_SLOT_WAIT_SECONDS = 5.0
_LOCK_NOT_AVAILABLE = "55P03"

# Hostnames that are permitted as OLLAMA_HOST targets.
# Prevents SSRF if the env var is misconfigured or tampered with.
_OLLAMA_ALLOWED_HOSTS = {"localhost", "127.0.0.1", "ollama", "::1"}


def validated_ollama_url(path: str) -> str:
    host = settings.OLLAMA_HOST
    parsed = urlparse(host)
    if parsed.hostname not in _OLLAMA_ALLOWED_HOSTS:
        raise ValueError(
            f"OLLAMA_HOST '{parsed.hostname}' is not in the allowlist "
            f"{_OLLAMA_ALLOWED_HOSTS}. Update _OLLAMA_ALLOWED_HOSTS if this "
            "host is intentional."
        )
    return f"{host}{path}"


REDACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "redactions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "reason": {"type": "string"},
                    "redaction_type": {
                        "type": "string",
                        "enum": ["PII", "OP_DATA"],
                    },
                },
                "required": ["text", "reason", "redaction_type"],
            },
        }
    },
    "required": ["redactions"],
}


# Gemma is asked for redaction types (the schema's enum, which reads naturally
# in a prompt); every other detector, the pipeline and resolution use detector
# labels. Without this, resolution's fallback turned every Gemma operational
# span into a Third-Party PII suggestion.
_LABEL_FOR_REDACTION_TYPE = {"OP_DATA": "OPERATIONAL", "PII": "THIRD_PARTY"}


def _build_norm_map(text: str) -> tuple[str, list[int]]:
    """
    Return (normalised_text, norm_to_orig) where normalised_text is lowercase
    with all whitespace runs collapsed to a single space, and norm_to_orig[i]
    is the original index of the i-th normalised character.
    """
    norm_chars = []
    norm_to_orig = []
    prev_was_space = False
    for i, c in enumerate(text):
        if c.isspace():
            if not prev_was_space:
                norm_chars.append(" ")
                norm_to_orig.append(i)
                prev_was_space = True
        else:
            norm_chars.append(c.lower())
            norm_to_orig.append(i)
            prev_was_space = False
    return "".join(norm_chars), norm_to_orig


def _find_phrase_in_chunk(
    phrase: str, chunk_text: str
) -> list[tuple[int, int]]:
    """
    Return a list of (start, end) offset tuples for all occurrences of phrase
    in chunk_text (chunk-local coordinates).

    Stage 1: exact str.find() — fast path, no overhead when Gemma output is clean.
    Stage 2: normalised fallback — lowercase + collapsed whitespace on both sides.
    When a normalised match is found, the returned offsets refer to the original
    chunk_text positions so the highlighted text always reflects the real document.
    """
    # Stage 1: exact match
    results = []
    start = 0
    while True:
        idx = chunk_text.find(phrase, start)
        if idx == -1:
            break
        results.append((idx, idx + len(phrase)))
        start = idx + len(phrase)
    if results:
        return results

    # Stage 2: normalised match
    norm_chunk, norm_to_orig = _build_norm_map(chunk_text)
    norm_phrase = re.sub(r"\s+", " ", phrase).lower()
    if not norm_phrase:
        return []

    start = 0
    while True:
        idx = norm_chunk.find(norm_phrase, start)
        if idx == -1:
            break
        orig_start = norm_to_orig[idx]
        orig_end = norm_to_orig[idx + len(norm_phrase) - 1] + 1
        results.append((orig_start, orig_end))
        start = idx + len(norm_phrase)

    return results


def _chunk_text(
    text: str, chunk_size: int, overlap: int
) -> list[tuple[str, int]]:
    """Split text into overlapping chunks, returning (chunk_text, offset) pairs."""
    if len(text) <= chunk_size:
        return [(text, 0)]

    chunks = []
    step = chunk_size - overlap
    start = 0
    while start < len(text):
        chunks.append((text[start : start + chunk_size], start))
        start += step
    return chunks


def _acquire_slot(is_cancelled=None):
    """Wait for a free Gemma slot.

    Returns ``(slot, seconds_waited)``, or None if the run was cancelled while
    waiting. The caller must pass the slot to _release_slot.

    A free slot is taken at once. Otherwise the worker waits in Postgres's own
    lock queue, which hands a released lock to a request already waiting, and
    puts a new request behind those. So a worker that has just sent a chunk
    can't take the slot straight back from one that was waiting: workers get
    turns, chunk by chunk. (Polling with pg_try_advisory_lock instead let the
    worker that had just released win nearly every time, so one document held
    Ollama for its whole run.) Each wait lasts _SLOT_WAIT_SECONDS, so a
    cancelled run notices within that.
    """
    slots = max(1, settings.OLLAMA_MAX_CONCURRENT)
    started = time.monotonic()
    with connection.cursor() as cursor:
        for slot in range(slots):
            cursor.execute(
                "SELECT pg_try_advisory_lock(%s, %s)",
                [_SLOT_LOCK_NAMESPACE, slot],
            )
            if cursor.fetchone()[0]:
                return slot, 0.0

    attempt = 0
    while True:
        if is_cancelled is not None and is_cancelled():
            return None
        slot = attempt % slots
        attempt += 1
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                # Local to this transaction; the lock itself is session-level
                # and outlives it.
                cursor.execute(
                    "SELECT set_config('lock_timeout', %s, true)",
                    [f"{int(_SLOT_WAIT_SECONDS * 1000)}ms"],
                )
                cursor.execute(
                    "SELECT pg_advisory_lock(%s, %s)",
                    [_SLOT_LOCK_NAMESPACE, slot],
                )
        except OperationalError as exc:
            if getattr(exc.__cause__, "pgcode", None) != _LOCK_NOT_AVAILABLE:
                raise
            continue
        return slot, time.monotonic() - started


def _release_slot(slot):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_unlock(%s, %s)", [_SLOT_LOCK_NAMESPACE, slot]
        )


def _call_ollama(
    chunk_text: str, chunk_offset: int, user_context: str, system_prompt: str
) -> list[dict] | None:
    """
    Send one chunk to Ollama and return spans with offsets corrected to the
    full document's coordinate space. Returns None if the chunk got no answer
    (the error is logged), and an empty list if Gemma found nothing.
    """
    user_message = f"{user_context}\n\nDocument text:\n{chunk_text}"

    try:
        response = requests.post(
            validated_ollama_url("/api/chat"),
            json={
                "model": settings.OLLAMA_MODEL,
                "stream": False,
                "format": REDACTION_SCHEMA,
                # Ollama's own default context is small (often 4096). A model
                # that reasons before answering can spend all of it thinking
                # and stop with no answer, so set it explicitly.
                "options": {"num_ctx": settings.OLLAMA_NUM_CTX},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
            },
            timeout=(10, settings.OLLAMA_TIMEOUT),  # (connect, read)
        )
        response.raise_for_status()
        body = response.json()
        if body.get("done_reason") == "length":
            logger.error(
                "Gemma reply cut off at the %s-token context limit; this "
                "chunk's suggestions are lost. Raise OLLAMA_NUM_CTX.",
                settings.OLLAMA_NUM_CTX,
            )
            return None
        content = body["message"]["content"]
        if isinstance(content, str):
            if not content.strip():
                # Under a JSON schema "nothing to redact" is an empty list,
                # so empty content means no answer was produced at all.
                logger.warning("Gemma returned an empty reply for a chunk")
                return None
            content = json.loads(content)
        redactions_raw = content["redactions"]
    except requests.exceptions.ReadTimeout:
        logger.error(
            "Gemma took longer than %ss on a chunk; this chunk's suggestions "
            "are lost. Check that `ollama ps` shows the model on the GPU; if "
            "it does and the GPU is just slow, raise OLLAMA_TIMEOUT.",
            settings.OLLAMA_TIMEOUT,
        )
        return None
    except Exception as exc:
        logger.error("Gemma extractor failed: %s", exc)
        return None

    logger.debug("Gemma raw redactions: %s", redactions_raw)

    results = []
    for item in redactions_raw:
        phrase = item.get("text", "").strip()
        if not phrase:
            continue
        matches = _find_phrase_in_chunk(phrase, chunk_text)
        if not matches:
            # The length, never the phrase: it is document text, and the
            # worker log outlives a case's retention.
            logger.warning(
                "Gemma returned a phrase not found in chunk (%d characters).",
                len(phrase),
            )
            continue
        for start, end in matches:
            results.append(
                {
                    "text": chunk_text[start:end],
                    "start_char": chunk_offset + start,
                    "end_char": chunk_offset + end,
                    "label": _LABEL_FOR_REDACTION_TYPE.get(
                        item.get("redaction_type"), "THIRD_PARTY"
                    ),
                    "entity_type": None,
                    "source": "LLM",
                }
            )

    return results


def extract_with_gemma(
    text: str,
    data_subject_name: str,
    data_subject_dob=None,
    is_cancelled=None,
    document_name=None,
    on_issue=None,
) -> list[dict]:
    """
    Calls Ollama with a structured output schema. Splits large documents into
    overlapping chunks so no content exceeds the model's context limit. Returns
    a list of entity dicts with start_char/end_char in full-document coordinates.
    ``entity_type`` is always None — the prompt asks only for a coarse redaction
    type, so there is no fine-grained label to carry.

    Each chunk waits for a free slot first (see _acquire_slot), so workers
    processing at once take turns at Ollama rather than queueing inside it.

    ``is_cancelled``, if given, is called before each chunk and while waiting
    for a slot; once it returns True the remaining chunks are skipped and the
    spans found so far are returned. The caller must then discard them.

    Progress is logged at INFO, each line naming ``document_name``, since
    several workers' lines interleave in one log.

    ``on_issue``, if given, is told how many chunks were lost, if any were
    (see detection.issues).

    Returns an empty list if OLLAMA_ENABLED is falsy or if all requests fail.
    """
    if not settings.OLLAMA_ENABLED:
        return []

    chunk_size = getattr(settings, "OLLAMA_CHUNK_SIZE", 4000)
    overlap = getattr(settings, "OLLAMA_CHUNK_OVERLAP", 200)

    user_context = f"Data subject: {data_subject_name}"
    if data_subject_dob:
        user_context += f", DOB: {data_subject_dob}"

    system_prompt = LLMPromptSettings.get().system_prompt
    chunks = _chunk_text(text, chunk_size, overlap)

    name = document_name or "document"
    total = len(chunks)
    started = time.monotonic()
    waited_total = 0.0
    lost = 0

    seen = set()
    results = []
    for done, (chunk_text, chunk_offset) in enumerate(chunks):
        # A chunk can take tens of seconds on the GPU, so a cancelled run
        # stops here rather than keeping it busy for the rest of the document.
        cancelled = is_cancelled is not None and is_cancelled()
        held = None if cancelled else _acquire_slot(is_cancelled)
        if held is None:
            logger.info(
                "Gemma: %s — run cancelled; skipping the remaining %d of %d "
                "chunks",
                name,
                len(chunks) - done,
                len(chunks),
            )
            break
        slot, waited = held
        waited_total += waited
        if waited >= 1:
            logger.info(
                "Gemma: %s — chunk %d/%d waited %.1fs for Ollama",
                name,
                done + 1,
                total,
                waited,
            )
        chunk_started = time.monotonic()
        try:
            spans = _call_ollama(
                chunk_text, chunk_offset, user_context, system_prompt
            )
        finally:
            _release_slot(slot)
        took = time.monotonic() - chunk_started
        if spans is None:
            lost += 1
            logger.info(
                "Gemma: %s — chunk %d/%d lost after %.1fs",
                name,
                done + 1,
                total,
                took,
            )
            continue
        logger.info(
            "Gemma: %s — chunk %d/%d done in %.1fs, %d suggestions",
            name,
            done + 1,
            total,
            took,
            len(spans),
        )
        for span in spans:
            key = (span["start_char"], span["end_char"])
            if key not in seen:
                seen.add(key)
                results.append(span)
    else:
        logger.info(
            "Gemma: %s — %d chunks in %.1fs (%.1fs waiting), %d lost",
            name,
            total,
            time.monotonic() - started,
            waited_total,
            lost,
        )
        if lost and on_issue is not None:
            on_issue(
                IssueKind.CONTEXTUAL_AI_INCOMPLETE, lost=lost, total=total
            )

    return results
