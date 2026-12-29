import uuid

from auditlog.registry import auditlog
from django.conf import settings
from django.db import models


class ControlDocument(models.Model):
    """
    A document in the control set: every correct redaction is highlighted, and
    no model is ever trained on it, so models can be compared on it.

    The text and highlights are read once, at upload. To change a control
    document, delete it and upload the new version.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    original_file = models.FileField(upload_to="control_docs/")
    extracted_text = models.TextField()
    highlights = models.JSONField(
        default=list,
        help_text=(
            "The highlighted spans, as [start, end, label] offsets into the "
            "extracted text."
        ),
    )
    text_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        help_text=(
            "Identifies the text, to keep the document out of training. "
            "Blank until it's first needed."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Kept when the account goes: removing a person mustn't shrink the set
    # every model is scored on.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="control_docs",
        on_delete=models.SET_NULL,
        null=True,
    )

    def highlight_count(self, label):
        """How many highlights of *label* were read from the file."""
        return sum(1 for _, _, found in self.highlights if found == label)

    def __str__(self):
        return f"ControlDocument: {self.name}"


# The text and highlights stay on the document itself, never in its history.
auditlog.register(
    ControlDocument,
    exclude_fields=["extracted_text", "highlights", "text_hash"],
)
