from urllib.parse import urljoin

from django.conf import settings
from django.db import models
from django.utils.encoding import filepath_to_uri
from rest_framework import serializers


class MediaFileField(serializers.FileField):
    """
    A file field that returns the file's /media/ path, whatever the storage.

    The frontend fetches the path through the signed-in API client, and
    MediaServeView reads the file from the storage, so every download is
    checked and audited. Two other forms were wrong:

    - DRF's FileField puts the request's scheme and host in front. The
      frontend's server-side fetches reach Django as http://backend:8000, a
      host the browser can't resolve.
    - The storage's own URL. For S3 that's a presigned link anyone holding it
      can use until it expires, without signing in or being audited; for
      Azure it isn't signed at all, so a private container refuses it.
    """

    def to_representation(self, value):
        if not value:
            return None
        return urljoin(settings.MEDIA_URL, filepath_to_uri(value.name))


class MediaFileFieldsMixin:
    """Make a ModelSerializer use MediaFileField for every model FileField."""

    serializer_field_mapping = {
        **serializers.ModelSerializer.serializer_field_mapping,
        models.FileField: MediaFileField,
    }
