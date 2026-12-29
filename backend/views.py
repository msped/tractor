import os

from django.core.exceptions import SuspiciousOperation
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from cases.audit import log_access
from cases.models import Case, Document, Export
from evaluation.models import ControlDocument
from training.models import TrainingDocument

# Every model whose files this view serves, with the field holding the file.
_FILE_OWNERS = (
    (Document, "original_file"),
    (Export, "export_file"),
    (Case, "export_file"),
    (TrainingDocument, "original_file"),
    (ControlDocument, "original_file"),
)

# Models whose files only administrators may download.
_ADMIN_ONLY = (TrainingDocument, ControlDocument)


def _file_owner(path):
    """The record whose file is stored at ``path``, or None."""
    for model, field in _FILE_OWNERS:
        owner = model.objects.filter(**{field: path}).first()
        if owner is not None:
            return owner
    return None


class MediaServeView(APIView):
    """
    Serve media files (uploaded originals, export packages) to
    authenticated users, and training and control documents to
    administrators only.

    In production Django does not serve MEDIA_URL itself and nginx proxies
    /media/ through to the backend, so without this view every FileField
    URL 404s — and serving the files straight from nginx would expose
    unredacted case documents without authentication.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, path):
        # A single open() call: missing files, directory paths, and
        # traversal attempts (SuspiciousOperation from safe_join) all
        # surface as 404 rather than 500, and remote storage backends
        # get one round-trip instead of exists() + open().
        try:
            file_handle = default_storage.open(path, "rb")
        except (
            SuspiciousOperation,
            FileNotFoundError,
            IsADirectoryError,
            PermissionError,
        ):
            raise Http404
        owner = _file_owner(path)
        if isinstance(owner, _ADMIN_ONLY) and not request.user.is_staff:
            file_handle.close()
            raise PermissionDenied()
        if owner is not None:
            log_access(owner, "download", request.user)
        return FileResponse(
            file_handle,
            as_attachment=True,
            filename=os.path.basename(path),
        )
