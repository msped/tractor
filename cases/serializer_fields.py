from django.db import models
from rest_framework import serializers


class MediaFileField(serializers.FileField):
    """
    A file field that returns the storage backend's own URL.

    DRF's FileField puts the request's scheme and host in front of a local
    path. The frontend's server-side fetches reach Django over the Docker
    network as http://backend:8000, so the browser was handed links to a host
    it can't resolve, and a link with the public host looked like a
    cloud-storage URL and was opened without the sign-in token.

    Local storage gives a path (/media/...), which the frontend fetches
    through the signed-in API client. S3 and Azure give a full presigned URL
    that carries its own access, which is returned unchanged.
    """

    def to_representation(self, value):
        if not value:
            return None
        try:
            return value.url
        except AttributeError:
            return None


class MediaFileFieldsMixin:
    """Make a ModelSerializer use MediaFileField for every model FileField."""

    serializer_field_mapping = {
        **serializers.ModelSerializer.serializer_field_mapping,
        models.FileField: MediaFileField,
    }
