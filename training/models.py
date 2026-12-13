import uuid
from datetime import timedelta

from auditlog.registry import auditlog
from django.db import models
from django.utils import timezone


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


class TrainingControl(SingletonModel):
    """
    What the system knows about a training run: whether one is going, and
    whether it has been asked to stop.

    Training can run for hours in a process nothing else owns. Both facts
    below are kept here, in the database, because that is the only thing
    every participant can see — the web process, the worker, a run started
    from a management command on another machine.

    **The stop signal.** There is no way to reach into a running process and
    ask it to stop, and killing it is destructive: ``train_model`` removes
    its half-written model directory in an ``except`` block, which a killed
    process never reaches, so every force-kill leaves hundreds of megabytes
    behind. So the run asks instead, polling ``cancel_requested`` and
    unwinding cleanly.

    **The heartbeat.** Whether a run is in progress used to be inferred from
    the task queue, which was wrong in a way that mattered: when django-q
    reaped a task at its timeout, the queue entry vanished while the process
    carried on training. The UI then showed nothing running and offered no
    way to stop it, and the "is one already going?" guard let a second run
    start alongside the first. A run now says so itself and keeps saying so,
    which makes a live run visible, stoppable, and impossible to double up
    on — and makes an abandoned one obvious, because its heartbeat goes
    stale rather than disappearing.
    """

    # A run that has not checked in for this long is treated as dead. Well
    # clear of the gap between checkpoints, so a slow batch is not mistaken
    # for a crash.
    STALE_AFTER = timedelta(minutes=15)

    cancel_requested = models.BooleanField(
        default=False,
        help_text=(
            "Set to ask an in-progress training run to stop at its next "
            "checkpoint. Cleared when a run starts."
        ),
    )
    started_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the current run began. NULL when nothing is running.",
    )
    heartbeat_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "Last time the running process checked in. A stale value means "
            "the run died without clearing up after itself."
        ),
    )
    pid = models.IntegerField(
        null=True,
        blank=True,
        help_text="OS process id of the run, to identify an abandoned one.",
    )

    @property
    def is_running(self):
        """Whether a run is in progress and still checking in."""
        if self.heartbeat_at is None:
            return False
        return timezone.now() - self.heartbeat_at < self.STALE_AFTER

    @property
    def is_stale(self):
        """A run that claimed to start but has stopped checking in."""
        return self.heartbeat_at is not None and not self.is_running

    @classmethod
    def holds_processing(cls, *, lock=False):
        """Whether document processing waits for a live training run.

        This is the training window: training needs the host's memory, so
        while a run is live no document starts processing. Keyed on the
        heartbeat, so a run that died stops holding once it goes stale.

        With ``lock=True`` the row is locked until the caller's transaction
        ends, so a run can't be released between this check and whatever the
        caller writes because of it. Must then be called inside
        transaction.atomic().
        """
        control = cls.objects.filter(pk=1)
        if lock:
            control = control.select_for_update()
        control = control.first()
        return control is not None and control.is_running

    def __str__(self):
        if self.is_running:
            return f"Training running since {self.started_at} (pid {self.pid})"
        if self.is_stale:
            return f"Training abandoned, last seen {self.heartbeat_at}"
        return "No training running"


class WorkerRecycle(models.Model):
    """
    A worker that has taken one of a training run's recycle tasks.

    Before training, the run asks every other worker to restart (see
    training.worker_memory). Each recycle task records its process here and
    waits until all of them have arrived, so one idle worker can't finish one
    and take a second while another idle worker keeps its models. The rows
    are only a meeting point: the next round clears them.
    """

    group = models.CharField(max_length=64)
    pid = models.IntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["group", "pid"], name="unique_worker_recycle_pid"
            )
        ]

    def __str__(self):
        return f"Worker {self.pid} in {self.group}"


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


class TrainingDocument(models.Model):
    """
    Represents a manually uploaded training document with highlights
    used to bootstrap or retrain models.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    original_file = models.FileField(upload_to="training_docs/")
    extracted_text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        "auth.User", related_name="training_docs", on_delete=models.CASCADE
    )
    processed = models.BooleanField(default=False)

    def __str__(self):
        return f"TrainingDoc: {self.name}"


class TrainingEntity(models.Model):
    """
    Entity annotations extracted from highlights in a TrainingDocument.
    """

    class EntityType(models.TextChoices):
        DS_INFORMATION = "DS_INFORMATION", "Data Subject Information"
        THIRD_PARTY = "THIRD_PARTY", "Third Party Information"
        OPERATIONAL = "OPERATIONAL", "Operational Information"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        TrainingDocument, related_name="entities", on_delete=models.CASCADE
    )
    start_char = models.IntegerField()
    end_char = models.IntegerField()
    label = models.CharField(max_length=50, choices=EntityType.choices)

    def __str__(self):
        return f"{self.label}: {self.start_char}-{self.end_char} \
            ({self.document.name})"


class TrainingRun(models.Model):
    """
    Record of a single SpanCat training run: how it ended, the model it
    produced if any, and its source data.

    A run gets its row as soon as it claims the training slot, so one that
    fails, is skipped or is stopped is still listed, with the reason. Only a
    run that succeeded has a model.
    """

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"
        STOPPED = "stopped", "Stopped"
        ABANDONED = "abandoned", "Abandoned"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    model = models.OneToOneField(
        "Model", on_delete=models.CASCADE, null=True, blank=True
    )
    source = models.CharField(
        max_length=20,
        choices=[
            ("training_docs", "Training Documents"),
            ("redactions", "Redactions"),
            ("both", "Both"),
        ],
    )
    # No default: a run always says how it stands, so a row created without
    # one is a mistake rather than something to paper over.
    status = models.CharField(max_length=20, choices=Status.choices)
    error = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Why a run didn't succeed, written by the app. Never the "
            "exception's own message, which can quote document text."
        ),
    )
    # The run's start: the row is created when the run claims the slot.
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    def finish(self, status, error="", model=None, finished_at=None):
        """Record how the run ended, by default as of now."""
        self.status = status
        self.error = error
        self.finished_at = finished_at or timezone.now()
        fields = ["status", "error", "finished_at"]
        if model is not None:
            self.model = model
            fields.append("model")
        self.save(update_fields=fields)

    def __str__(self):
        target = self.model.name if self.model else self.get_status_display()
        return f"TrainingRun {self.id} -> {target}"


class TrainingRunTrainingDoc(models.Model):
    """Join table linking a TrainingRun to the TrainingDocuments used as its source."""

    training_run = models.ForeignKey(TrainingRun, on_delete=models.CASCADE)
    document = models.ForeignKey("TrainingDocument", on_delete=models.CASCADE)


class TrainingRunCaseDoc(models.Model):
    """Join table linking a TrainingRun to the case Documents used as its source."""

    training_run = models.ForeignKey(TrainingRun, on_delete=models.CASCADE)
    document = models.ForeignKey("cases.Document", on_delete=models.CASCADE)

    def get_additional_data(self):
        # Tags the audit entry with its case document, so the case's deletion
        # purges it (see cases.audit.case_audit_entries).
        return {"document_id": str(self.document_id)}


auditlog.register(TrainingDocument)
auditlog.register(TrainingRun)
auditlog.register(Model)
auditlog.register(TrainingEntity)
auditlog.register(TrainingRunTrainingDoc)
auditlog.register(TrainingRunCaseDoc)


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


auditlog.register(CustomRecognizer)
auditlog.register(CustomPattern)
auditlog.register(CustomDenyListItem)
auditlog.register(LLMPromptSettings)
