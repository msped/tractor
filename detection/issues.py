"""
Problems that don't stop a document being processed.

Each is reported by calling the ``on_issue`` a caller passed in, as
``on_issue(kind, **details)``. The details are for people to read later, so
they hold counts, names and reason codes: never document text, and never an
exception's message, which can quote it.
"""

from django.db import models


class IssueKind(models.TextChoices):
    # details: ``model``, and ``used_instead`` if the worker still had the
    # previous model loaded.
    TRAINED_MODEL_NOT_LOADED = (
        "TRAINED_MODEL_NOT_LOADED",
        "Trained model not loaded",
    )
    # details: how many sections were ``lost``, of the ``total``. Empty if the
    # whole stage failed.
    CONTEXTUAL_AI_INCOMPLETE = (
        "CONTEXTUAL_AI_INCOMPLETE",
        "Contextual AI incomplete",
    )
    # details: ``reason``, a PlainTextReason.
    PDF_READ_AS_TEXT = "PDF_READ_AS_TEXT", "PDF read as plain text"


class PlainTextReason(models.TextChoices):
    OVER_PAGE_LIMIT = "over_page_limit"
    LAYOUT_FAILED = "layout_failed"
    TEXT_MISSING = "text_missing"
