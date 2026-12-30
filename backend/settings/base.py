import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    raise ValueError("SECRET_KEY environment variable must be set")

# Public origin the frontend is served from. Used both for the Microsoft OAuth
# callback URL and (in production) as the sole allowed CORS origin.
FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:3000")

INSTALLED_APPS = [
    "django.contrib.sites",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "auditlog",
    "rest_framework_simplejwt.token_blacklist",
    "rest_framework",
    "rest_framework.authtoken",
    "rest_framework_simplejwt",
    "corsheaders",
    "dj_rest_auth",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.microsoft",
    "django_q",
    "authentication",
    "cases",
    "detection",
    "training",
    "evaluation",
    "django_cleanup.apps.CleanupConfig",
]

SITE_ID = 1

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "authentication.middleware.AuditlogMiddleware",
]

ROOT_URLCONF = "backend.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "backend.wsgi.application"


# Database
# Priority 1: DATABASE_URL  (e.g. postgresql://user:pass@host:5432/db)
# Priority 2: Individual POSTGRES_* variables (Docker Compose default)

_database_url = os.environ.get("DATABASE_URL")

if _database_url:
    _db_config = dj_database_url.parse(_database_url)
else:
    _db_config = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB"),
        "USER": os.environ.get("POSTGRES_USER"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD"),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }

DATABASES = {
    "default": {
        **_db_config,
        "CONN_MAX_AGE": 600,
        "TEST": {"NAME": "testdatabase"},
    }
}


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",  # noqa: E501
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",  # noqa: E501
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",  # noqa: E501
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",  # noqa: E501
    },
]


LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


STATIC_URL = "/static/"

MEDIA_URL = "/media/"

# Keeps the tests' uploads out of MEDIA_ROOT.
TEST_RUNNER = "backend.runner.TemporaryMediaRunner"

# Media file storage backend — set MEDIA_STORAGE=s3 or MEDIA_STORAGE=azure
# to use cloud storage. django-storages and both backends' packages are
# always installed.
_MEDIA_STORAGE = os.environ.get("MEDIA_STORAGE", "local")

if _MEDIA_STORAGE == "s3":
    STORAGES = {
        "default": {
            "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
            "OPTIONS": {
                "bucket_name": os.environ.get("AWS_STORAGE_BUCKET_NAME"),
                "region_name": os.environ.get(
                    "AWS_S3_REGION_NAME", "us-east-1"
                ),
                "access_key": os.environ.get("AWS_ACCESS_KEY_ID"),
                "secret_key": os.environ.get("AWS_SECRET_ACCESS_KEY"),
            },
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
elif _MEDIA_STORAGE == "azure":
    STORAGES = {
        "default": {
            "BACKEND": "storages.backends.azure_storage.AzureStorage",
            "OPTIONS": {
                "account_name": os.environ.get("AZURE_ACCOUNT_NAME"),
                "account_key": os.environ.get("AZURE_ACCOUNT_KEY"),
                "azure_container": os.environ.get("AZURE_CONTAINER"),
            },
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "authentication.authentication.APIKeyAuthentication",
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    # Rate limits are opt-in per view via `throttle_scope`; only the auth
    # endpoints below are throttled (brute-force / credential-stuffing defence).
    "DEFAULT_THROTTLE_RATES": {
        "login": "10/min",
    },
    "EXCEPTION_HANDLER": "backend.exception_handler.api_exception_handler",
}

REST_AUTH = {
    "USE_JWT": True,
    "JWT_AUTH_HTTPONLY": False,
    "USER_DETAILS_SERIALIZER": "authentication.serializers.UserDetailsSerializer",
}

APPEND_SLASH = False

_JWT_SIGNING_KEY = os.environ.get("JWT_SIGNING_KEY")
if not _JWT_SIGNING_KEY:
    raise ValueError("JWT_SIGNING_KEY environment variable must be set")

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=60),
    "REFRESH_TOKEN_LIFETIME": timedelta(hours=24),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "SIGNING_KEY": _JWT_SIGNING_KEY,
    "ALGORITHM": "HS512",
}

ACCOUNT_EMAIL_VERIFICATION = "none"

DELETE_ORIGINAL_FILES = os.environ.get(
    "DELETE_ORIGINAL_FILES", "false"
).lower() in ("true", "1", "yes")
DELETE_ORIGINAL_FILES_AFTER_DAYS = int(
    os.environ.get("DELETE_ORIGINAL_FILES_AFTER_DAYS", 30)
)

# Read only when a case is created; changing it does not move the retention
# date of an existing case.
CASE_RETENTION_YEARS = int(os.environ.get("CASE_RETENTION_YEARS", 6))
AUTO_CASE_DELETION_ENABLED = os.environ.get(
    "AUTO_CASE_DELETION_ENABLED", "true"
).lower() in ("true", "1", "yes")
RETENTION_WARNING_DAYS = int(os.environ.get("RETENTION_WARNING_DAYS", 30))

# Longest span, in tokens, that the SpanCat ngram suggester will propose — and
# therefore the longest span the model can learn or predict. Raising it costs
# roughly linear extra time per document and grows peak memory considerably
# faster, so size it to the training host; lowering it silently makes longer
# annotations unlearnable. Takes effect on the next training run, not on an
# existing model, whose ceiling is fixed in its own config.
SPANCAT_MAX_SPAN_TOKENS = int(os.environ.get("SPANCAT_MAX_SPAN_TOKENS", 40))

# HuggingFace IDs of the GLiNER model and of Docling's layout model.
# `manage.py download_models` fetches them.
GLINER_MODEL = os.environ.get("GLINER_MODEL", "urchade/gliner_medium-v2.1")
DOCLING_MODEL = os.environ.get(
    "DOCLING_MODEL", "docling-project/docling-layout-heron"
)

# Pages of a PDF given to Docling's layout detection at a time. Its memory
# grows with the pages converted at once (about 55MB each, on top of about
# 1.3GB, in early tests), so this caps what a long PDF can take. The result is
# the same whatever the size (see detection.pdf_structure._detect_layout).
PDF_STRUCTURE_PAGE_CHUNK = int(os.environ.get("PDF_STRUCTURE_PAGE_CHUNK", 20))
# A PDF with more pages than this skips layout detection and is read as plain
# text, because detection and the detectors after it share one task's time
# limit (Q_CLUSTER["timeout"]). 0 turns layout detection off. Provisional
# until it's timed on a real host (#265).
PDF_STRUCTURE_MAX_PAGES = int(os.environ.get("PDF_STRUCTURE_MAX_PAGES", 200))

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://ollama:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "gemma4:e4b")
OLLAMA_ENABLED = os.environ.get("OLLAMA_ENABLED", "False").lower() in (
    "true",
    "1",
    "yes",
)
OLLAMA_CHUNK_SIZE = int(os.environ.get("OLLAMA_CHUNK_SIZE", 4000))
OLLAMA_CHUNK_OVERLAP = int(os.environ.get("OLLAMA_CHUNK_OVERLAP", 200))
# Context window per request, in tokens: prompt + chunk + the model's reasoning
# + its answer. gemma4:e4b on a 4000-char chunk used ~1.9k prompt and up to
# ~5k output tokens, so Ollama's usual 4096 default cuts it off. Lower it only
# with a smaller OLLAMA_CHUNK_SIZE; it costs VRAM on the Ollama host.
OLLAMA_NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX", 16384))
# Seconds to wait for Gemma's reply to one chunk before giving up on it. A GPU
# answers a 4000-char chunk in well under a minute; CPU and Apple Metal hosts
# can take several. Every chunk of a document runs inside one processing task,
# which django-q stops after Q_CLUSTER["timeout"] (1800s), so keep
# chunks-per-document x OLLAMA_TIMEOUT comfortably below that. The timeout
# starts once the chunk holds a Gemma slot (see OLLAMA_MAX_CONCURRENT), so it
# no longer counts time spent waiting behind other documents' chunks.
OLLAMA_TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT", 120))
# How many chunks all workers together send to Ollama at once. Must match
# Ollama's own OLLAMA_NUM_PARALLEL: any more and the extra requests queue
# inside Ollama, where their wait counts against OLLAMA_TIMEOUT again.
OLLAMA_MAX_CONCURRENT = int(os.environ.get("OLLAMA_MAX_CONCURRENT", 1))
# Gemma's Operational Data spans fill only the characters no other detector
# covers (ADR-0005). A span or leftover piece shorter than this, after
# trimming whitespace and separators, is dropped so reviewers don't get
# scraps or short system printouts. Chosen by replaying three sets of saved
# eval output for 15 highlighted documents through every detector (#195 and
# the 2026-11-28 GPU run): at 30 every set rescues as many highlighted
# characters SpanCat missed as at 20, with less text outside the highlights
# (e.g. 1,564 -> 1,355 characters, 41 -> 32 suggestions). From 35 rescued
# characters start to fall.
GEMMA_GAP_FILL_MIN_CHARS = int(os.environ.get("GEMMA_GAP_FILL_MIN_CHARS", 30))

Q_CLUSTER = {
    "name": "DjangORM",
    # Worker processes, each processing one document at a time. Every worker
    # loads its own copy of the models, and on a GPU host the card's memory
    # runs out first: with Gemma off, 6 workers peaked at 18.3GB of a 20GB
    # card and 8 filled it and hung the NVIDIA driver. See "Worker count" in
    # docs/running/operations.md.
    "workers": int(os.environ.get("QCLUSTER_WORKERS", 4)),
    # `timeout` is the default a worker may spend on a task and CAN be raised
    # per task (model training enqueues itself with timeout=7200). `retry` is
    # cluster-wide and cannot, so it has to exceed the longest per-task
    # timeout in the codebase — otherwise the broker re-delivers a task that
    # is still legitimately running, a second worker starts it from scratch,
    # and it repeats every `retry` seconds forever. Training is the only task
    # long enough to hit this: at 2100 it could never exceed 35 minutes, and
    # ran in an endless restart loop when it tried.
    #
    # train_model's own "is one already running?" guard does not catch this —
    # django-q writes Task rows on completion, so mid-run there is no row for
    # it to see.
    "timeout": 1800,
    "retry": 7500,
    # A task that failed is acknowledged rather than put back on the queue.
    # The key is plural: django-q ignores "ack_failure" here, and a failed
    # task then ran once more after `retry` until max_attempts acked it.
    "ack_failures": True,
    "max_attempts": 2,
    "queue_limit": 50,
    "bulk": 10,
    "orm": "default",
    # Recurring jobs are Schedule rows, which django-q has no setting for;
    # see cases/schedules.py.
}


# Without an explicit LOGGING config, Django's default only wires the `django`
# logger behind a require_debug_true filter. With DEBUG=False our own loggers
# (cases.*, detection.*, training.*, evaluation.*, authentication.*) fall
# through to Python's lastResort handler: stderr, WARNING and above, no
# timestamp, no logger name. Every logger.info in the export/retention/training
# paths is dropped, and errors arrive with no context. Wire the app loggers
# explicitly so container logs capture them.
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": (
                "{asctime} {levelname} {name} {module}:{lineno} {message}"
            ),
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        # django.request logs 4xx at WARNING and 5xx at ERROR with the request
        # path attached — the trail that was missing during the login outage.
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "authentication": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "cases": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "detection": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "training": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "evaluation": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        # django-q only sets its own level and handler when no logger above it
        # has a handler. The root handler above counts, so without this entry
        # the worker's startup and task lines fall to root's WARNING and the
        # worker log shows nothing while it runs normally.
        "django-q": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
    },
}
