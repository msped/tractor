from django_q.models import Schedule
from rest_framework import serializers

from cases.models import Document
from cases.serializer_fields import MediaFileFieldsMixin

from .models import (
    TrainingDocument,
    TrainingRun,
    TrainingRunCaseDoc,
    TrainingRunTrainingDoc,
)


class ScheduleKwargsField(serializers.CharField):
    """Stores an object of task kwargs as the Python literal django-q's
    scheduler reads back with ``ast.literal_eval``."""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            return repr(data)
        return super().to_internal_value(data)


TRAIN_MODEL_FUNC = "training.tasks.train_model"


class ScheduleSerializer(serializers.ModelSerializer):
    """django-q runs whatever dotted path a schedule's ``func`` holds, so the
    client never sets it: every schedule made here runs training."""

    kwargs = ScheduleKwargsField(
        required=False, allow_blank=True, allow_null=True
    )

    def create(self, validated_data):
        validated_data["func"] = TRAIN_MODEL_FUNC
        return super().create(validated_data)

    class Meta:
        model = Schedule
        fields = [
            "id",
            "func",
            "kwargs",
            "schedule_type",
            "next_run",
            "repeats",
        ]
        read_only_fields = ["func"]


class TrainingDocumentSerializer(
    MediaFileFieldsMixin, serializers.ModelSerializer
):
    created_by_username = serializers.ReadOnlyField(
        source="created_by.username"
    )

    class Meta:
        model = TrainingDocument
        fields = [
            "id",
            "name",
            "original_file",
            "created_at",
            "created_by_username",
            "processed",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "created_by_username",
            "processed",
        ]


class TrainingRunTrainingDocSerializer(
    MediaFileFieldsMixin, serializers.ModelSerializer
):
    """Serializer for training documents in a training run."""

    class Meta:
        model = TrainingDocument
        fields = ["id", "name", "created_at", "original_file"]


class TrainingRunCaseDocSerializer(serializers.ModelSerializer):
    """Serializer for case documents in a training run."""

    case_id = serializers.ReadOnlyField(source="case.id")

    class Meta:
        model = Document
        fields = ["id", "filename", "case_id"]


class TrainingRunSerializer(serializers.ModelSerializer):
    # Only a run that succeeded has a model; the rest serialize these as null.
    model_name = serializers.ReadOnlyField(source="model.name", default=None)
    f1_score = serializers.ReadOnlyField(source="model.f1_score", default=None)
    precision = serializers.ReadOnlyField(
        source="model.precision", default=None
    )
    recall = serializers.ReadOnlyField(source="model.recall", default=None)
    training_documents = serializers.SerializerMethodField()
    case_documents = serializers.SerializerMethodField()

    class Meta:
        model = TrainingRun
        fields = [
            "id",
            "model_name",
            "source",
            "status",
            "error",
            "created_at",
            "finished_at",
            "f1_score",
            "precision",
            "recall",
            "training_documents",
            "case_documents",
        ]

    def get_training_documents(self, obj):
        training_doc_links = TrainingRunTrainingDoc.objects.filter(
            training_run=obj
        ).select_related("document")
        documents = [link.document for link in training_doc_links]
        return TrainingRunTrainingDocSerializer(documents, many=True).data

    def get_case_documents(self, obj):
        case_doc_links = TrainingRunCaseDoc.objects.filter(
            training_run=obj
        ).select_related("document", "document__case")
        documents = [link.document for link in case_doc_links]
        return TrainingRunCaseDocSerializer(documents, many=True).data
