from django.urls import path

from .views import (
    CustomRecognizerDetailView,
    CustomRecognizerListCreateView,
    LLMPromptSettingsView,
    ModelDetailView,
    ModelListCreateView,
    ModelSetActiveView,
    RunManualTrainingView,
    StopTrainingView,
    TrainingDocumentViewSet,
    TrainingRunViewSet,
    TrainingScheduleViewSet,
    TrainingStatusView,
    TrainingWindowView,
    ValidateRegexView,
)

urlpatterns = [
    path(
        "model-management/custom-recognizers",
        CustomRecognizerListCreateView.as_view(),
        name="custom-recognizer-list",
    ),
    path(
        "model-management/custom-recognizers/<uuid:pk>",
        CustomRecognizerDetailView.as_view(),
        name="custom-recognizer-detail",
    ),
    path(
        "model-management/regex/validate",
        ValidateRegexView.as_view(),
        name="validate-regex",
    ),
    path(
        "llm-prompt-settings",
        LLMPromptSettingsView.as_view(),
        name="llm-prompt-settings",
    ),
    path("models", ModelListCreateView.as_view(), name="model-list-create"),
    path("models/<uuid:pk>", ModelDetailView.as_view(), name="model-detail"),
    path(
        "models/<uuid:pk>/set-active",
        ModelSetActiveView.as_view(),
        name="model-set-active",
    ),
    path(
        "model-management/run-now",
        RunManualTrainingView.as_view(),
        name="training-run-now",
    ),
    path(
        "training-docs",
        TrainingDocumentViewSet.as_view({"get": "list", "post": "create"}),
        name="training-document-list",
    ),
    path(
        "training-docs/<uuid:pk>",
        TrainingDocumentViewSet.as_view(
            {
                "get": "retrieve",
                "put": "update",
                "patch": "partial_update",
                "delete": "destroy",
            }
        ),
        name="training-document-detail",
    ),
    path(
        "schedules",
        TrainingScheduleViewSet.as_view({"get": "list", "post": "create"}),
        name="schedule-list",
    ),
    path(
        "schedules/<int:pk>",
        TrainingScheduleViewSet.as_view(
            {"get": "retrieve", "put": "update", "delete": "destroy"}
        ),
        name="schedule-detail",
    ),
    path(
        "training-runs",
        TrainingRunViewSet.as_view({"get": "list"}),
        name="training-run-list",
    ),
    path(
        "training-runs/<uuid:pk>",
        TrainingRunViewSet.as_view({"get": "retrieve"}),
        name="training-run-detail",
    ),
    path(
        "model-management/status",
        TrainingStatusView.as_view(),
        name="training-status",
    ),
    path(
        "training-window",
        TrainingWindowView.as_view(),
        name="training-window",
    ),
    path(
        "model-management/training/stop",
        StopTrainingView.as_view(),
        name="training-stop",
    ),
]
