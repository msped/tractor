from unittest.mock import MagicMock, call, patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings

from training.tests.base import NetworkBlockerMixin

from ..loader import (
    GLiNERModelManager,
    SpanCatModelManager,
    _get_device,
    _load_spancat_model,
    _ModelManagerBase,
    gliner_local_path,
    use_gpu_if_available,
)
from ..models import Model


class GetDeviceTests(TestCase):
    @patch("torch.cuda.is_available", return_value=True)
    @patch("torch.backends.mps.is_available", return_value=False)
    def test_returns_cuda_when_available(self, mock_mps, mock_cuda):
        self.assertEqual(_get_device(), "cuda")

    @patch("torch.cuda.is_available", return_value=False)
    @patch("torch.backends.mps.is_available", return_value=True)
    def test_returns_mps_when_cuda_unavailable(self, mock_mps, mock_cuda):
        self.assertEqual(_get_device(), "mps")

    @patch("torch.cuda.is_available", return_value=False)
    @patch("torch.backends.mps.is_available", return_value=False)
    def test_returns_cpu_as_fallback(self, mock_mps, mock_cuda):
        self.assertEqual(_get_device(), "cpu")

    @patch("torch.cuda.is_available", return_value=True)
    @patch("torch.backends.mps.is_available", return_value=True)
    def test_cuda_takes_priority_over_mps(self, mock_mps, mock_cuda):
        self.assertEqual(_get_device(), "cuda")


class GLiNERModelManagerTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        GLiNERModelManager._instance = None

    @patch("detection.loader._load_gliner_model")
    def test_get_instance_is_singleton(self, mock_load):
        instance1 = GLiNERModelManager.get_instance()
        instance2 = GLiNERModelManager.get_instance()
        self.assertIs(instance1, instance2)

    @patch("detection.loader._load_gliner_model")
    def test_initialization_does_not_load_from_db(self, mock_load):
        """GLiNER is not tracked in the DB — init never calls _load_gliner_model."""
        GLiNERModelManager.get_instance()
        mock_load.assert_not_called()

    @override_settings(GLINER_MODEL="example/other-model")
    @patch("detection.loader.os.path.isdir", return_value=True)
    @patch("detection.loader._load_gliner_model")
    def test_get_model_loads_the_local_copy_of_the_set_model(
        self, mock_load, mock_isdir
    ):
        manager = GLiNERModelManager.get_instance()
        manager.get_model()

        mock_load.assert_called_once_with(
            gliner_local_path("example/other-model")
        )
        self.assertEqual(manager.model_name, "example/other-model")

    @patch("detection.loader.os.path.isdir", return_value=False)
    @patch("detection.loader._load_gliner_model")
    def test_get_model_loads_default(self, mock_load, mock_isdir):
        """get_model() falls back to HuggingFace when local path is absent."""
        mock_model = MagicMock()
        mock_load.return_value = mock_model

        manager = GLiNERModelManager.get_instance()
        result = manager.get_model()

        mock_load.assert_called_once_with(settings.GLINER_MODEL)
        self.assertIs(result, mock_model)
        self.assertEqual(manager.model_name, settings.GLINER_MODEL)

    @patch("detection.loader._load_gliner_model")
    def test_get_model_returns_cached_model(self, mock_load):
        """get_model() returns the cached model without reloading."""
        mock_load.return_value = MagicMock()

        manager = GLiNERModelManager.get_instance()
        manager.get_model()
        manager.get_model()

        mock_load.assert_called_once()

    @patch("detection.loader._load_gliner_model")
    def test_switch_model(self, mock_load):
        """switch_model() loads the named model from its DB path."""
        model_entry = Model.objects.create(
            name="custom_gliner", path="/path/to/custom"
        )

        manager = GLiNERModelManager.get_instance()
        manager.switch_model("custom_gliner")

        mock_load.assert_called_with("/path/to/custom")
        self.assertEqual(manager.model_name, "custom_gliner")
        model_entry.refresh_from_db()
        self.assertTrue(model_entry.is_active)


class UseGpuIfAvailableTests(SimpleTestCase):
    """spaCy goes on the GPU only where cupy reaches an NVIDIA card."""

    def test_stays_on_the_cpu_without_a_cuda_gpu(self):
        with (
            patch("thinc.compat.has_cupy_gpu", False),
            patch("thinc.api.require_gpu") as require_gpu,
            patch("thinc.api.set_gpu_allocator") as set_allocator,
        ):
            self.assertFalse(use_gpu_if_available())

        require_gpu.assert_not_called()
        set_allocator.assert_not_called()

    def test_moves_to_the_gpu_then_routes_memory_through_pytorch(self):
        """
        In that order: thinc ignores the allocator request while the current
        ops are still on the CPU, so the other way round cupy keeps its own pool.
        """
        calls = MagicMock()
        with (
            patch("thinc.compat.has_cupy_gpu", True),
            patch("thinc.api.require_gpu", calls.require_gpu),
            patch("thinc.api.set_gpu_allocator", calls.set_gpu_allocator),
        ):
            self.assertTrue(use_gpu_if_available())

        self.assertEqual(
            calls.mock_calls,
            [call.require_gpu(), call.set_gpu_allocator("pytorch")],
        )


class LoadSpanCatModelTests(TestCase):
    def test_picks_the_device_before_loading(self):
        """A model's weights stay on the device that was current when it loaded."""
        calls = []
        with (
            patch(
                "detection.loader.use_gpu_if_available",
                side_effect=lambda: calls.append("device") or True,
            ),
            patch("spacy.load", side_effect=lambda path: calls.append("load")),
        ):
            _load_spancat_model("/models/spancat")

        self.assertEqual(calls, ["device", "load"])


class SpanCatModelManagerTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        SpanCatModelManager._instance = None

    @patch("detection.loader._load_spancat_model")
    def test_get_instance_is_singleton(self, mock_load):
        instance1 = SpanCatModelManager.get_instance()
        instance2 = SpanCatModelManager.get_instance()
        self.assertIs(instance1, instance2)

    @patch("detection.loader._load_spancat_model")
    def test_initialization_loads_active_model(self, mock_load):
        """Manager loads the active SpanCat model on init."""
        mock_nlp = MagicMock()
        mock_load.return_value = mock_nlp

        active_model = Model.objects.create(
            name="spancat_v1", path="/path/to/spancat_v1", is_active=True
        )

        manager = SpanCatModelManager.get_instance()

        mock_load.assert_called_once_with(active_model.path)
        self.assertEqual(manager.model_name, active_model.name)
        self.assertIs(manager.model, mock_nlp)

    @patch("detection.loader._load_spancat_model")
    def test_get_model_returns_none_when_no_model_trained(self, mock_load):
        """get_model() returns None gracefully if no SpanCat model exists."""
        Model.objects.all().delete()

        manager = SpanCatModelManager.get_instance()
        result = manager.get_model()

        self.assertIsNone(result)
        mock_load.assert_not_called()

    @patch("detection.loader._load_spancat_model")
    def test_get_model_returns_cached_model(self, mock_load):
        """get_model() returns cached model without reloading."""
        Model.objects.create(
            name="spancat_v1", path="/path/to/spancat_v1", is_active=True
        )

        manager = SpanCatModelManager.get_instance()
        self.assertEqual(mock_load.call_count, 1)

        manager.get_model()
        self.assertEqual(mock_load.call_count, 1)

    @patch("detection.loader._load_spancat_model")
    def test_switch_model(self, mock_load):
        """Test switching to a different SpanCat model."""
        active_model = Model.objects.create(
            name="spancat_v1", path="/path/to/spancat_v1", is_active=True
        )
        inactive_model = Model.objects.create(
            name="spancat_v2", path="/path/to/spancat_v2", is_active=False
        )

        manager = SpanCatModelManager.get_instance()
        mock_load.assert_called_once_with(active_model.path)

        manager.switch_model("spancat_v2")

        mock_load.assert_called_with(inactive_model.path)
        self.assertEqual(mock_load.call_count, 2)
        self.assertEqual(manager.model_name, "spancat_v2")

        active_model.refresh_from_db()
        inactive_model.refresh_from_db()
        self.assertFalse(active_model.is_active)
        self.assertTrue(inactive_model.is_active)

    @patch("detection.loader._load_spancat_model")
    def test_get_model_follows_model_activated_in_another_process(
        self, mock_load
    ):
        """Activation happens in a web process; documents are processed in a
        long-lived worker process with its own manager. The worker must pick
        up the newly active model rather than keep the one it loaded first."""
        mock_load.side_effect = lambda path: f"nlp<{path}>"
        Model.objects.create(name="spancat_v1", path="/m/v1", is_active=True)
        v2 = Model.objects.create(name="spancat_v2", path="/m/v2")

        worker_manager = SpanCatModelManager.get_instance()
        self.assertEqual(worker_manager.get_model(), "nlp</m/v1>")

        # What the web process's ModelSetActiveView leaves behind in the DB.
        v2.is_active = True
        v2.save()

        self.assertEqual(worker_manager.get_model(), "nlp</m/v2>")
        self.assertEqual(worker_manager.get_model_entry(), v2)

    @patch("detection.loader._load_spancat_model")
    def test_get_model_returns_none_once_no_model_is_active(self, mock_load):
        v1 = Model.objects.create(
            name="spancat_v1", path="/m/v1", is_active=True
        )
        manager = SpanCatModelManager.get_instance()
        self.assertIsNotNone(manager.get_model())

        Model.objects.filter(pk=v1.pk).update(is_active=False)

        self.assertIsNone(manager.get_model())
        self.assertIsNone(manager.get_model_entry())

    @patch("detection.loader._load_spancat_model")
    def test_failed_reload_keeps_the_model_already_loaded(self, mock_load):
        mock_load.side_effect = lambda path: f"nlp<{path}>"
        Model.objects.create(name="spancat_v1", path="/m/v1", is_active=True)
        v2 = Model.objects.create(name="spancat_v2", path="/m/v2")
        manager = SpanCatModelManager.get_instance()
        manager.get_model()

        v2.is_active = True
        v2.save()
        mock_load.side_effect = RuntimeError("files missing")

        with self.assertLogs("detection.loader", level="WARNING"):
            self.assertEqual(manager.get_model(), "nlp</m/v1>")

    @patch("detection.loader._load_spancat_model")
    def test_no_active_model_on_init(self, mock_load):
        """No model loaded during init if no active SpanCat model."""
        Model.objects.all().delete()

        manager = SpanCatModelManager.get_instance()

        self.assertIsNone(manager.model)
        self.assertIsNone(manager.model_name)
        self.assertIsNone(manager.model_entry)
        mock_load.assert_not_called()

    @patch("detection.loader._load_spancat_model")
    def test_db_failure_at_init_degrades_gracefully(self, mock_load):
        """A DB error during startup leaves model=None instead of crashing."""
        Model.objects.create(
            name="spancat_v1", path="/path/to/spancat_v1", is_active=True
        )
        mock_load.side_effect = RuntimeError("simulated load failure")

        with self.assertLogs("detection.loader", level="WARNING") as cm:
            manager = SpanCatModelManager.get_instance()

        self.assertIsNone(manager.model)
        self.assertTrue(
            any(
                "SpanCat model could not be loaded" in line
                for line in cm.output
            )
        )


class ModelManagerBaseTests(TestCase):
    def test_subclasses_have_independent_instances_and_locks(self):
        """Each subclass gets its own _instance and _lock via __init_subclass__."""
        self.assertIsNot(GLiNERModelManager._lock, SpanCatModelManager._lock)
        self.assertIsNot(GLiNERModelManager._lock, _ModelManagerBase._lock)
