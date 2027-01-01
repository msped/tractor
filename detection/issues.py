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
