from django.urls import path

from .views import (
    ControlDocumentViewSet,
    ModelDetailView,
    ModelListCreateView,
    ModelScoreView,
    ModelSetActiveView,
    ScoreAllModelsView,
)

urlpatterns = [
    path(
        "control-docs",
        ControlDocumentViewSet.as_view({"get": "list", "post": "create"}),
        name="control-document-list",
    ),
    path(
        "control-docs/<uuid:pk>",
        ControlDocumentViewSet.as_view(
            {
                "get": "retrieve",
                "patch": "partial_update",
                "delete": "destroy",
            }
        ),
        name="control-document-detail",
    ),
    path("models", ModelListCreateView.as_view(), name="model-list-create"),
    path(
        "models/score", ScoreAllModelsView.as_view(), name="score-all-models"
    ),
    path("models/<uuid:pk>", ModelDetailView.as_view(), name="model-detail"),
    path(
        "models/<uuid:pk>/set-active",
        ModelSetActiveView.as_view(),
        name="model-set-active",
    ),
    path(
        "models/<uuid:pk>/score", ModelScoreView.as_view(), name="model-score"
    ),
]
