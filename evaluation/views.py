from rest_framework import mixins, viewsets
from rest_framework.permissions import IsAdminUser

from detection.extraction import text_hash
from detection.uploads import check_docx_upload, refusal

from .documents import UnreadableDocument, read_control_document
from .models import ControlDocument
from .overlap import reason_not_to_control
from .serializers import ControlDocumentSerializer


class ControlDocumentViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """
    Upload, list and delete the control set's documents.

    There's no update: the text and highlights are read from the file at
    upload, so a changed document is deleted and uploaded again.
    """

    permission_classes = [IsAdminUser]
    queryset = (
        ControlDocument.objects.select_related("created_by")
        .defer("extracted_text")
        .order_by("-created_at")
    )
    serializer_class = ControlDocumentSerializer

    def perform_create(self, serializer):
        uploaded_file = serializer.validated_data["original_file"]
        check_docx_upload(uploaded_file)
        try:
            text, highlights = read_control_document(uploaded_file)
        except UnreadableDocument as e:
            raise refusal(str(e)) from e
        digest = text_hash(text)
        reason = reason_not_to_control(digest)
        if reason:
            raise refusal(reason)
        serializer.save(
            created_by=self.request.user,
            text_hash=digest,
            extracted_text=text,
            highlights=highlights,
        )
