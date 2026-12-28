import os
import tempfile
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.utils import timezone
from django_q import worker as django_q_worker
from django_q.conf import Conf
from django_q.models import Task

from detection.extractors.presidio_provider import PresidioEngineProvider
from detection.loader import (
    GLiNERModelManager,
    PdfLayoutModelManager,
    SpanCatModelManager,
)
from detection.models import Model

from .. import worker_memory
from ..models import WorkerRecycle
from .base import NetworkBlockerMixin


class RestoreMaxRssMixin:
    """Recycling sets a django-q global; put it back so no other test sees it."""

    def setUp(self):
        super().setUp()
        original = Conf.MAX_RSS
        self.addCleanup(setattr, Conf, "MAX_RSS", original)


class _Clock:
    """A monotonic clock that moves only when the code under test sleeps."""

    def __init__(self, on_sleep=None):
        self.now = 0.0
        self.sleeps = 0
        self.on_sleep = on_sleep

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.sleeps += 1
        if self.on_sleep:
            self.on_sleep()

    def patch(self):
        return patch.multiple(
            worker_memory.time, monotonic=self.monotonic, sleep=self.sleep
        )


class RecycleThisWorkerTests(RestoreMaxRssMixin, TestCase):
    def test_django_q_recycles_the_worker_after_its_task(self):
        """django-q2's worker loop calls rss_check() after every task and
        leaves when it is True. An upgrade that changes either fails here
        rather than silently leaving every worker's memory in place."""
        Conf.MAX_RSS = None
        self.assertFalse(django_q_worker.rss_check())

        worker_memory.recycle_this_worker()

        self.assertTrue(django_q_worker.rss_check())


class RecycleIdleWorkerTests(RestoreMaxRssMixin, TestCase):
    def test_recycles_once_every_idle_worker_has_arrived(self):
        WorkerRecycle.objects.create(group="g", pid=1)
        WorkerRecycle.objects.create(group="g", pid=2)
        clock = _Clock()

        with clock.patch():
            worker_memory.recycle_idle_worker("g", 3)

        self.assertEqual(clock.sleeps, 0)
        self.assertTrue(
            WorkerRecycle.objects.filter(group="g", pid=os.getpid()).exists()
        )
        self.assertTrue(django_q_worker.rss_check())

    def test_holds_its_worker_until_the_others_arrive(self):
        """So this worker can't finish and take a second recycle task while
        another idle worker keeps its models."""
        clock = _Clock(
            on_sleep=lambda: WorkerRecycle.objects.get_or_create(
                group="g", pid=clock.sleeps + 100
            )
        )

        with clock.patch():
            worker_memory.recycle_idle_worker("g", 3)

        self.assertEqual(clock.sleeps, 2)
        self.assertTrue(django_q_worker.rss_check())

    def test_recycles_anyway_when_a_worker_never_arrives(self):
        """A worker busy with an export never takes its task; the others
        don't wait for it forever."""
        clock = _Clock()

        with clock.patch():
            worker_memory.recycle_idle_worker("g", 3)

        self.assertGreaterEqual(
            clock.now, worker_memory.RECYCLE_BARRIER_SECONDS
        )
        self.assertTrue(django_q_worker.rss_check())

    def test_a_previous_rounds_workers_dont_count(self):
        WorkerRecycle.objects.create(group="earlier", pid=1)
        WorkerRecycle.objects.create(group="earlier", pid=2)
        clock = _Clock()

        with clock.patch():
            worker_memory.recycle_idle_worker("g", 3)

        self.assertGreater(clock.sleeps, 0)


@patch.object(Conf, "WORKERS", 4)
@patch("training.worker_memory.async_task")
class RecycleOtherWorkersTests(TestCase):
    def _finish(self, group, count):
        now = timezone.now()
        for _ in range(count):
            Task.objects.create(
                id=uuid.uuid4().hex,
                name="recycle",
                func="training.worker_memory.recycle_idle_worker",
                group=group,
                started=now,
                stopped=now,
            )

    def _group(self, async_task):
        return async_task.call_args.kwargs["group"]

    def test_asks_every_other_worker_to_restart(self, async_task):
        clock = _Clock(
            on_sleep=lambda: self._finish(self._group(async_task), 3)
        )

        with clock.patch():
            self.assertTrue(worker_memory.recycle_other_workers())

        self.assertEqual(async_task.call_count, 3)
        for call in async_task.call_args_list:
            self.assertEqual(
                call.args,
                (
                    "training.worker_memory.recycle_idle_worker",
                    call.kwargs["group"],
                    3,
                ),
            )
        groups = {call.kwargs["group"] for call in async_task.call_args_list}
        self.assertEqual(len(groups), 1)

    def test_carries_on_and_logs_when_a_worker_doesnt_restart(
        self, async_task
    ):
        clock = _Clock(
            on_sleep=lambda: self._finish(self._group(async_task), 0)
        )
        self._finish("someone-else", 3)

        with (
            clock.patch(),
            self.assertLogs("training.worker_memory", "WARNING") as logs,
        ):
            self.assertFalse(worker_memory.recycle_other_workers())

        self.assertIn("Only 0 of 3 worker(s) restarted", logs.output[0])
        self.assertGreaterEqual(clock.now, worker_memory.RECYCLE_WAIT_SECONDS)

    def test_keeps_the_run_alive_while_it_waits(self, async_task):
        clock = _Clock()
        should_stop = MagicMock()
        should_stop.side_effect = lambda _stage: (
            clock.sleeps == 2 and self._finish(self._group(async_task), 3)
        )

        with clock.patch():
            worker_memory.recycle_other_workers(should_stop)

        self.assertEqual(should_stop.call_count, 3)

    def test_clears_the_previous_rounds_arrivals(self, async_task):
        WorkerRecycle.objects.create(group="earlier", pid=1)
        clock = _Clock(
            on_sleep=lambda: self._finish(self._group(async_task), 3)
        )

        with clock.patch():
            worker_memory.recycle_other_workers()

        self.assertFalse(WorkerRecycle.objects.exists())

    def test_a_single_worker_has_no_one_else_to_restart(self, async_task):
        # Inside the test: a method decorator would be undone by the class's.
        with patch.object(Conf, "WORKERS", 1):
            self.assertTrue(worker_memory.recycle_other_workers())

        async_task.assert_not_called()


class UnloadCachedModelsTests(NetworkBlockerMixin, TestCase):
    def setUp(self):
        super().setUp()
        GLiNERModelManager._instance = None
        SpanCatModelManager._instance = None
        PresidioEngineProvider.reset_for_tests()
        self.addCleanup(setattr, GLiNERModelManager, "_instance", None)
        self.addCleanup(setattr, SpanCatModelManager, "_instance", None)
        self.addCleanup(PresidioEngineProvider.reset_for_tests)
        PdfLayoutModelManager._instance = None
        self.addCleanup(setattr, PdfLayoutModelManager, "_instance", None)

    @patch("detection.loader._load_spancat_model")
    @patch("detection.loader._load_gliner_model")
    def test_models_are_dropped_and_load_again_for_the_next_document(
        self, load_gliner, load_spancat
    ):
        Model.objects.create(
            name="active", path="/models/active", is_active=True
        )
        load_gliner.side_effect = lambda _path: MagicMock(name="gliner")
        load_spancat.side_effect = lambda _path: MagicMock(name="spancat")
        gliner = GLiNERModelManager.get_instance()
        spancat = SpanCatModelManager.get_instance()
        gliner.get_model()

        worker_memory.unload_cached_models()

        self.assertIsNone(gliner.model)
        self.assertIsNone(spancat.model)
        self.assertIsNotNone(gliner.get_model())
        self.assertIsNotNone(spancat.get_model())
        self.assertEqual(load_gliner.call_count, 2)
        self.assertEqual(load_spancat.call_count, 2)

    @patch("detection.loader._load_pdf_layout_model")
    def test_the_pdf_layout_model_is_dropped_and_loads_again(self, load):
        load.side_effect = lambda _path: MagicMock(name="docling")
        manager = PdfLayoutModelManager.get_instance()
        manager.get_model()

        worker_memory.unload_cached_models()

        self.assertIsNone(manager.model)
        self.assertIsNotNone(manager.get_model())
        self.assertEqual(load.call_count, 2)

    @patch("detection.loader._load_spancat_model")
    def test_a_worker_that_loaded_nothing_loads_nothing(self, load_spancat):
        """Building SpanCat's manager loads the active model, which is the
        opposite of unloading."""
        Model.objects.create(
            name="active", path="/models/active", is_active=True
        )

        worker_memory.unload_cached_models()

        load_spancat.assert_not_called()
        self.assertIsNone(SpanCatModelManager._instance)

    def test_presidio_builds_a_fresh_engine_for_the_next_document(self):
        provider = PresidioEngineProvider.get_instance()
        before = provider.acquire_snapshot()

        worker_memory.unload_cached_models()

        self.assertIsNot(provider.acquire_snapshot(), before)


class AvailableMemoryTests(TestCase):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp())
        root_patch = patch.object(worker_memory, "_CGROUP_ROOT", self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        host_patch = patch.object(
            worker_memory.psutil,
            "virtual_memory",
            return_value=MagicMock(available=20 * 1024**3),
        )
        host_patch.start()
        self.addCleanup(host_patch.stop)

    def _write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_the_container_limit_wins_when_it_is_lower(self):
        self._write("memory.max", f"{16 * 1024**3}\n")
        self._write("memory.current", f"{10 * 1024**3}\n")
        # Page cache the kernel can reclaim counts as available.
        self._write("memory.stat", f"anon 1\ninactive_file {2 * 1024**3}\n")

        self.assertEqual(worker_memory.available_memory(), 8 * 1024**3)

    def test_the_host_figure_wins_when_it_is_lower(self):
        self._write("memory.max", f"{64 * 1024**3}\n")
        self._write("memory.current", f"{1 * 1024**3}\n")

        self.assertEqual(worker_memory.available_memory(), 20 * 1024**3)

    def test_an_unlimited_container_uses_the_host_figure(self):
        self._write("memory.max", "max\n")
        self._write("memory.current", f"{30 * 1024**3}\n")

        self.assertEqual(worker_memory.available_memory(), 20 * 1024**3)

    def test_cgroup_v1(self):
        self._write("memory/memory.limit_in_bytes", f"{12 * 1024**3}\n")
        self._write("memory/memory.usage_in_bytes", f"{4 * 1024**3}\n")
        self._write(
            "memory/memory.stat", f"total_inactive_file {1 * 1024**3}\n"
        )

        self.assertEqual(worker_memory.available_memory(), 9 * 1024**3)

    def test_cgroup_v1_unlimited(self):
        self._write("memory/memory.limit_in_bytes", "9223372036854771712\n")
        self._write("memory/memory.usage_in_bytes", f"{4 * 1024**3}\n")

        self.assertEqual(worker_memory.available_memory(), 20 * 1024**3)

    def test_outside_a_container(self):
        self.assertEqual(worker_memory.available_memory(), 20 * 1024**3)


class FreeMemoryForTrainingTests(TestCase):
    @patch("training.worker_memory.available_memory", return_value=8 * 1024**3)
    @patch("training.worker_memory.unload_cached_models")
    @patch("training.worker_memory.recycle_other_workers")
    def test_logs_available_memory_before_training(
        self, recycle, unload, _available
    ):
        should_stop = MagicMock()

        with self.assertLogs("training.worker_memory", "INFO") as logs:
            worker_memory.free_memory_for_training(should_stop)

        recycle.assert_called_once_with(should_stop)
        unload.assert_called_once()
        self.assertIn(
            "Available memory before training: 8.0 GB", logs.output[-1]
        )
