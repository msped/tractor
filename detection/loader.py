import logging
import os
from threading import Lock

from django.conf import settings

from detection.models import Model

logger = logging.getLogger(__name__)

# Docling's models, downloaded once by `python manage.py download_models`: the
# layout model (settings.DOCLING_MODEL) and the table-structure model, each in
# its own folder.
PDF_LAYOUT_MODELS_PATH = os.path.join(
    settings.BASE_DIR, "nlp_models", "docling"
)
DOCLING_TABLE_MODEL = "docling-project/docling-models"


def gliner_local_path(model_id):
    """Where `python manage.py download_models` saves a GLiNER model."""
    name = model_id.replace("/", "_").replace("-", "_").replace(".", "_")
    return os.path.join(settings.BASE_DIR, "nlp_models", name)


def docling_folder(model_id):
    """The folder name Docling looks for a model under."""
    return model_id.replace("/", "--")


def docling_layout_spec(model_id):
    """Docling's description of a layout model, from its HuggingFace ID."""
    from docling.datamodel.layout_model_specs import LayoutModelConfig

    return LayoutModelConfig(
        name=model_id, repo_id=model_id, revision="main", model_path=""
    )


def _get_device():
    """Return the best available compute device.

    Priority: CUDA (NVIDIA) > MPS (Apple Silicon) > CPU.

    This import is intentionally deferred (called only from within the
    already-lazy load functions) to avoid pulling in torch at module
    import time, which would break freezegun in the test suite."""
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def use_gpu_if_available():
    """Put spaCy on an NVIDIA GPU if one can be reached. Returns True if so.

    Call it before loading a pipeline: a model's weights stay on whichever
    device was current when it loaded.

    Not spacy.prefer_gpu(), which counts Apple's MPS as a GPU too. On MPS
    thinc runs only PyTorch layers on the GPU, and these pipelines have none,
    so it would change the code path without speeding anything up. CUDA needs
    cupy, which is installed only on Linux x86_64.

    GPU memory is drawn through PyTorch's allocator, so spaCy shares one pool
    with GLiNER instead of cupy holding a second one on the same card.

    For document processing only: training stays on the CPU (see
    training.spancat.build_pipeline).
    """
    from thinc.api import require_gpu, set_gpu_allocator
    from thinc.compat import has_cupy_gpu

    if not has_cupy_gpu:
        return False
    require_gpu()
    # After require_gpu(), not before: thinc routes cupy through PyTorch only
    # once the current ops are on the GPU, and silently does nothing otherwise.
    set_gpu_allocator("pytorch")
    return True


def _load_gliner_model(path):
    """Lazy GLiNER import — deferred until first model load so that
    importing this module does not pull in transformers/pandas at startup
    (which would break freezegun in the test suite).

    Loads from the local nlp_models/ directory (downloaded once via
    `python manage.py download_models`). Falls back to fetching from
    HuggingFace if the local copy is not present.

    The model is moved to the best available device (CUDA, MPS, or CPU)."""
    from gliner import GLiNER

    if os.path.isdir(path):
        model = GLiNER.from_pretrained(path, local_files_only=True)
    else:
        model = GLiNER.from_pretrained(path)
    return model.to(_get_device())


def load_spancat_model(path):
    """Lazy spaCy import — same reason as GLiNER: avoids freezegun crash.

    Loads onto an NVIDIA GPU when cupy can reach one. Apple Silicon and
    other machines run SpanCat on the CPU (GLiNER still benefits from MPS)."""
    import spacy

    on_gpu = use_gpu_if_available()
    logger.info(
        "Loading SpanCat model %s on the %s.", path, "GPU" if on_gpu else "CPU"
    )
    return spacy.load(path)


def _load_pdf_layout_model(path):
    """Build Docling's PDF converter: layout and table structure, no OCR.

    Lazy import for the same reason as GLiNER: Docling pulls in torch.

    Loads from *path* when both models have been downloaded there. Otherwise
    Docling fetches them into its own cache on first use, as GLiNER does
    without a local copy.

    The text Docling reads is not used (see detection.pdf_structure), only
    where it finds headings, paragraphs, tables and their cells."""
    from docling.datamodel.accelerator_options import AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        LayoutOptions,
        PdfPipelineOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    downloaded = all(
        os.path.isdir(os.path.join(path, docling_folder(model_id)))
        for model_id in (settings.DOCLING_MODEL, DOCLING_TABLE_MODEL)
    )
    options = PdfPipelineOptions(
        artifacts_path=path if downloaded else None,
        layout_options=LayoutOptions(
            model_spec=docling_layout_spec(settings.DOCLING_MODEL)
        ),
        do_ocr=False,
        do_table_structure=True,
        accelerator_options=AcceleratorOptions(device=_get_device()),
    )
    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=options)
        }
    )


class _ModelManagerBase:
    """Shared singleton machinery for model managers.

    Each concrete subclass automatically gets its own _instance and _lock
    via __init_subclass__, so subclasses never share state.
    """

    _instance = None
    _lock = Lock()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls._instance = None
        cls._lock = Lock()

    def __init__(self):
        self.model = None
        self.model_name = None
        self.model_entry = None

    @classmethod
    def get_instance(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def unload_cached(cls):
        """Drop this process's cached model, if it has loaded one.

        Doesn't create the singleton: SpanCat's loads the active model when
        it is built, which is the opposite of what unloading is for. The next
        get_model() loads it again.
        """
        with cls._lock:
            instance = cls._instance
        if instance is not None:
            instance.model = instance.model_name = instance.model_entry = None


class GLiNERModelManager(_ModelManagerBase):
    """Manages the GLiNER model singleton.

    The model is not tracked in the DB and is loaded lazily on the first
    get_model() call rather than at singleton construction time.
    """

    def load_model(self, path, name=None):
        self.model = _load_gliner_model(path)
        self.model_name = name or path
        self.model_entry = Model.objects.filter(name=self.model_name).first()

    def get_model(self):
        if self.model is None:
            name = settings.GLINER_MODEL
            path = gliner_local_path(name)
            self.model = _load_gliner_model(
                path if os.path.isdir(path) else name
            )
            self.model_name = name
        return self.model

    def get_model_entry(self):
        return self.model_entry

    def switch_model(self, model_name):
        model_entry = Model.objects.get(name=model_name)
        self.load_model(model_entry.path, model_entry.name)
        if not model_entry.is_active:
            model_entry.is_active = True
            model_entry.save(update_fields=["is_active"])


class SpanCatModelManager(_ModelManagerBase):
    """Manages the SpanCat model singleton.

    Attempts to load the active model from the DB at construction time.
    A DB failure at startup is caught and logged — the manager starts with
    model=None so the pipeline degrades gracefully to GLiNER+Presidio+Gemma.
    """

    def __init__(self):
        super().__init__()
        # The name of the active model, when the last attempt to load it
        # failed.
        self.not_loaded = None
        try:
            self._sync_with_active_model()
        except Exception:
            logger.warning(
                "SpanCat model could not be loaded at startup — "
                "pipeline will run without SpanCat until next request.",
                exc_info=True,
            )

    def _sync_with_active_model(self):
        """Hold whichever model the database marks active.

        A model is activated from a web process, but documents are processed
        in long-lived worker processes that each hold their own manager. Only
        the database is shared, so it is checked on every use: a manager that
        loaded a model once and kept it would go on processing with a model
        the admin had already replaced.
        """
        active_model = Model.objects.filter(is_active=True).first()
        if active_model is None:
            self.model = self.model_name = self.model_entry = None
            self.not_loaded = None
            return
        if self.model is None or self.model_name != active_model.name:
            # Cleared below, so it stays set if loading raises.
            self.not_loaded = active_model.name
            self.load_model(active_model.path, active_model.name)
        self.not_loaded = None

    def load_model(self, path, name=None):
        self.model = load_spancat_model(path)
        self.model_name = name or path
        self.model_entry = Model.objects.filter(name=self.model_name).first()

    def _sync_or_keep_current(self):
        try:
            self._sync_with_active_model()
        except Exception:
            # Keep whatever is already loaded rather than failing the document.
            logger.warning("SpanCat model reload failed.", exc_info=True)

    def get_model(self):
        """Return the active SpanCat model, or None if none is active."""
        self._sync_or_keep_current()
        return self.model

    def get_model_entry(self):
        """Return the Model row for the model get_model() returns."""
        self._sync_or_keep_current()
        return self.model_entry

    def switch_model(self, model_name):
        model_entry = Model.objects.get(name=model_name)
        self.load_model(model_entry.path, model_entry.name)
        if not model_entry.is_active:
            model_entry.is_active = True
            model_entry.save(update_fields=["is_active"])


class PdfLayoutModelManager(_ModelManagerBase):
    """Holds this process's Docling converter, built on the first PDF.

    Each worker builds its own, like the other models, so a worker that never
    sees a PDF never loads it.
    """

    def get_model(self):
        if self.model is None:
            self.model = _load_pdf_layout_model(PDF_LAYOUT_MODELS_PATH)
            self.model_name = "docling"
        return self.model
