from rest_framework import serializers

from cases.serializer_fields import MediaFileFieldsMixin
from detection.serializers import ModelSerializer

from .models import ControlDocument, ModelScore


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
            "data_subject_name",
            "data_subject_dob",
        ]
        read_only_fields = ["id", "created_at"]

    def get_operational_highlights(self, obj) -> int:
        return obj.highlight_count("OPERATIONAL")

    def get_third_party_highlights(self, obj) -> int:
        return obj.highlight_count("THIRD_PARTY")


class ControlDocumentUpdateSerializer(ControlDocumentSerializer):
    """The same, where only the data subject can be changed."""

    class Meta(ControlDocumentSerializer.Meta):
        read_only_fields = [
            field
            for field in ControlDocumentSerializer.Meta.fields
            if not field.startswith("data_subject_")
        ]


class ScoredModelSerializer(ModelSerializer):
    """A model with how it did on the control set."""

    control_score = serializers.SerializerMethodField()

    class Meta(ModelSerializer.Meta):
        fields = [*ModelSerializer.Meta.fields, "control_score"]

    def _current(self):
        # Worked out from every control document, so once for a whole list.
        if "fingerprints" not in self.context:
            self.context["fingerprints"] = (
                ControlDocument.current_fingerprints()
            )
        return self.context["fingerprints"]

    def get_control_score(self, obj) -> dict | None:
        """
        The latest attempt's status, with the latest figures there are, which
        may be from an earlier attempt, and whether the whole process's are
        current. None when there's no control set.
        """
        current = self._current()
        if not current.control_set:
            return None

        latest, scored = ModelScore.latest_for(obj)
        status, error = latest.outcome if latest else (None, "")
        return {
            "status": status,
            "error": error,
            "figures": scored and scored.summary(current),
            "whole_process": scored and scored.whole_process_state(current),
        }
