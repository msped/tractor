from rest_framework import serializers

from cases.serializer_fields import MediaFileFieldsMixin

from .models import ControlDocument


class ControlDocumentSerializer(
    MediaFileFieldsMixin, serializers.ModelSerializer
):
    """A control document without its text: only how much is highlighted."""

    created_by_username = serializers.ReadOnlyField(
        source="created_by.username", default=None
    )
    operational_highlights = serializers.SerializerMethodField()
    third_party_highlights = serializers.SerializerMethodField()

    class Meta:
        model = ControlDocument
        fields = [
            "id",
            "name",
            "original_file",
            "created_at",
            "created_by_username",
            "operational_highlights",
            "third_party_highlights",
        ]
        read_only_fields = ["id", "created_at"]

    def get_operational_highlights(self, obj) -> int:
        return obj.highlight_count("OPERATIONAL")

    def get_third_party_highlights(self, obj) -> int:
        return obj.highlight_count("THIRD_PARTY")
