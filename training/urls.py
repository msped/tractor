from django.urls import path

from .views import (
    RunManualTrainingView,
    StopTrainingView,
    TrainingDocumentViewSet,
    TrainingRunViewSet,
    TrainingScheduleViewSet,
    TrainingStatusView,
    TrainingWindowView,
)

urlpatterns = [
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
