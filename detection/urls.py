from django.urls import path

from .views import (
    CustomRecognizerDetailView,
    CustomRecognizerListCreateView,
    LLMPromptSettingsView,
    ModelDetailView,
    ModelListCreateView,
    ModelSetActiveView,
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
]
