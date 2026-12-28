import uuid

from auditlog.registry import auditlog
from django.db import models


class SingletonModel(models.Model):
    """Abstract base for settings models that should have exactly one row (pk=1)."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Model(models.Model):
    """
    Represents a trained SpanCat model version.
    GLiNER is zero-shot and system-managed — it is never stored here.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(
        max_length=255,
        unique=True,
        help_text="A unique name for the model version (e.g., v2.1-timestamp).",
    )
    path = models.CharField(
        max_length=512,
        unique=True,
        help_text="The absolute file path to the trained model directory.",
    )
    is_active = models.BooleanField(
        default=False,
        help_text="Designates if this model is the one currently used for processing.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    precision = models.FloatField(
        null=True, blank=True, help_text="Precision score from evaluation."
    )
    recall = models.FloatField(
        null=True, blank=True, help_text="Recall score from evaluation."
    )
    f1_score = models.FloatField(
        null=True, blank=True, help_text="F1 score from evaluation."
    )

    def __str__(self):
        return f"{self.name} ({'Active' if self.is_active else 'Inactive'})"

    def save(self, *args, **kwargs):
        # Ensure only one model can be active at a time.
        if self.is_active:
            Model.objects.filter(is_active=True).exclude(pk=self.pk).update(
                is_active=False
            )
        super().save(*args, **kwargs)

    class Meta:
        ordering = ["-created_at"]


class CustomRecognizer(models.Model):
    """A user-defined Presidio recognizer consisting of regex patterns and/or deny-list terms."""

    class EntityType(models.TextChoices):
        THIRD_PARTY = "THIRD_PARTY", "Third-Party PII"
        OPERATIONAL = "OPERATIONAL", "Operational Data"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255, unique=True)
    description = models.TextField(blank=True, default="")
    entity_type = models.CharField(max_length=20, choices=EntityType.choices)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({'Active' if self.is_active else 'Inactive'})"


class CustomPattern(models.Model):
    """A regex pattern belonging to a CustomRecognizer."""

    recognizer = models.ForeignKey(
        CustomRecognizer, related_name="patterns", on_delete=models.CASCADE
    )
    name = models.CharField(max_length=255, blank=True, default="")
    regex = models.TextField()
    score = models.FloatField(default=0.85)

    def __str__(self):
        return f"Pattern for {self.recognizer.name}"


class CustomDenyListItem(models.Model):
    """A literal deny-list term belonging to a CustomRecognizer."""

    recognizer = models.ForeignKey(
        CustomRecognizer, related_name="deny_list", on_delete=models.CASCADE
    )
    value = models.CharField(max_length=500)

    def __str__(self):
        return f"'{self.value}' for {self.recognizer.name}"


DEFAULT_SYSTEM_PROMPT = """You are a disclosure specialist preparing documents for release under a Subject
Access Request (UK GDPR / DPA 2018). The data subject is named below. Mark every passage
that must be withheld, as two types:

OP_DATA - operational information about how the organisation works, which must not be
released whatever it says about the data subject:
- internal log, incident or occurrence entries and their free-text narrative
- investigative actions, tactics, methods, decisions and rationale
- interview plans, interview summaries and narrative of what was asked or put to someone
- exhibit / evidence lists, exhibit references and descriptions
- staff, officer and system identifiers, reference numbers, internal team or unit names
- contact channel labels and internal contact details

PII - information about a third party (anyone other than the data subject): what they
said, did, witnessed or experienced, their circumstances, and their personal details.
Isolated names are found by other tools; mark the passage that discloses something.

Rules:
- Copy each passage VERBATIM from the document, character for character.
- Mark the WHOLE passage: whole sentences, whole table cells, whole list entries.
  Do not split one passage into fragments.
- Do not mark text that is only about the data subject and is not operational.
- When unsure whether something is operational, mark it."""


class LLMPromptSettings(SingletonModel):
    system_prompt = models.TextField(default=DEFAULT_SYSTEM_PROMPT)

    class Meta(SingletonModel.Meta):
        verbose_name = "LLM Prompt Settings"
        verbose_name_plural = "LLM Prompt Settings"


auditlog.register(Model)
auditlog.register(CustomRecognizer)
auditlog.register(CustomPattern)
auditlog.register(CustomDenyListItem)
auditlog.register(LLMPromptSettings)
