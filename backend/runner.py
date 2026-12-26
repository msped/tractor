import tempfile

from django.test import override_settings
from django.test.runner import DiscoverRunner


class TemporaryMediaRunner(DiscoverRunner):
    """
    Runs the tests with an empty, temporary MEDIA_ROOT, removed at the end.

    Uploads in tests would otherwise stay in the developer's own media folder.
    django-cleanup doesn't remove them: it deletes a file once the change to
    its row is committed, and a TestCase rolls every test back.
    """

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._media = tempfile.TemporaryDirectory(prefix="tractor_test_media_")
        self._media_setting = override_settings(MEDIA_ROOT=self._media.name)
        self._media_setting.enable()

    def teardown_test_environment(self, **kwargs):
        self._media_setting.disable()
        self._media.cleanup()
        super().teardown_test_environment(**kwargs)
