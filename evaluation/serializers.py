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
        ]
        read_only_fields = ["id", "created_at"]

    def get_operational_highlights(self, obj) -> int:
        return obj.highlight_count("OPERATIONAL")

    def get_third_party_highlights(self, obj) -> int:
        return obj.highlight_count("THIRD_PARTY")


class ScoredModelSerializer(ModelSerializer):
    """A model with how it did on the control set."""

    control_score = serializers.SerializerMethodField()

    class Meta(ModelSerializer.Meta):
        fields = [*ModelSerializer.Meta.fields, "control_score"]

    def _control_set(self):
        # Worked out from every control document, so once for a whole list.
        if "control_set" not in self.context:
            self.context["control_set"] = ControlDocument.current_fingerprint()
        return self.context["control_set"]

    def get_control_score(self, obj) -> dict | None:
        """
        The latest attempt's status, with the latest figures there are, which
        may be from an earlier attempt. None when there's no control set.
        """
        control_set = self._control_set()
        if not control_set:
            return None

        # Newest first. Filtered here so a prefetch is used.
        scores = list(obj.control_scores.all())
        status, error = scores[0].outcome if scores else (None, "")
        scored = next(
            (s for s in scores if s.status == ModelScore.Status.SUCCEEDED),
            None,
        )
        return {
            "status": status,
            "error": error,
            "figures": scored
            and {
                **scored.figures,
                "documents": len(scored.documents),
                "scored_at": scored.finished_at,
                "out_of_date": scored.fingerprint != control_set,
            },
        }
