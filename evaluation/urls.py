from django.urls import path

from .views import ControlDocumentViewSet

urlpatterns = [
    path(
        "control-docs",
        ControlDocumentViewSet.as_view({"get": "list", "post": "create"}),
        name="control-document-list",
    ),
    path(
        "control-docs/<uuid:pk>",
        ControlDocumentViewSet.as_view(
            {"get": "retrieve", "delete": "destroy"}
        ),
        name="control-document-detail",
    ),
]
