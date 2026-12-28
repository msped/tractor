"""
Freeing the workers' memory around a training run (the training window).

Every django-q worker keeps the models it loaded while processing documents,
about 3.6GB each, and CPU training peaks at about 16GB on top. Before training
starts, the other workers restart and the training worker drops its own
cached models. After the run, the training worker restarts too.

A worker can only be restarted from inside: a task sets ``Conf.MAX_RSS = 1``
and django-q's worker loop, which checks memory after every task, then
leaves cleanly once the task's result is queued. The sentinel starts a
replacement that loads nothing until its next document. Killing an idle
worker from outside deadlocks the cluster instead, because an idle worker
holds the task queue's read lock while it waits on it (#229).
"""

import gc
import logging
import os
import sys
import time
import uuid
from pathlib import Path

import psutil
from django_q.conf import Conf
from django_q.models import Task
from django_q.tasks import async_task

from detection.extractors.presidio_provider import PresidioEngineProvider
from detection.loader import (
    GLiNERModelManager,
    PdfLayoutModelManager,
    SpanCatModelManager,
)

from .models import WorkerRecycle

logger = logging.getLogger(__name__)

# How long a recycle task waits for the others to be picked up. Long enough
# for every idle worker to take one; a worker still busy with something else
# (an export) is not waited for beyond it.
RECYCLE_BARRIER_SECONDS = 30
# How long training waits for the recycle tasks to finish before it carries
# on without them. Covers the barrier plus a busy worker's short task.
RECYCLE_WAIT_SECONDS = 60
_POLL_SECONDS = 0.5

_CGROUP_ROOT = Path("/sys/fs/cgroup")


def recycle_this_worker():
    """Make the worker running this task restart once the task returns.

    Relies on django-q2's worker loop calling rss_check() after each task,
    which reads Conf.MAX_RSS at that point; a test pins that behaviour.
    Harmless outside a worker: nothing else reads it.
    """
    Conf.MAX_RSS = 1


def recycle_idle_worker(group, expected):
    """Task: restart the worker that runs it, once every idle worker has one.

    Waits at a barrier until *expected* workers have arrived (or the barrier
    times out), so each idle worker takes exactly one of these rather than
    one worker finishing two. A fresh replacement picking one up late is
    harmless: it has nothing loaded.
    """
    WorkerRecycle.objects.get_or_create(group=group, pid=os.getpid())
    deadline = time.monotonic() + RECYCLE_BARRIER_SECONDS
    while (
        WorkerRecycle.objects.filter(group=group).count() < expected
        and time.monotonic() < deadline
    ):
        time.sleep(_POLL_SECONDS)
    recycle_this_worker()


def recycle_other_workers(should_stop=None):
    """Restart every worker but this one, and wait for them to go.

    Returns True if they all did within RECYCLE_WAIT_SECONDS. Training
    carries on either way: a worker that didn't restart only means less
    memory freed. *should_stop* is called while waiting, so a run can beat
    its heartbeat and honour Stop.
    """
    expected = int(Conf.WORKERS) - 1
    if expected < 1:
        return True

    WorkerRecycle.objects.all().delete()
    group = f"training-recycle-{uuid.uuid4().hex[:12]}"
    for _ in range(expected):
        async_task(
            "training.worker_memory.recycle_idle_worker",
            group,
            expected,
            group=group,
        )

    deadline = time.monotonic() + RECYCLE_WAIT_SECONDS
    while True:
        if should_stop is not None:
            should_stop("while restarting the other workers")
        finished = Task.objects.filter(group=group).count()
        if finished >= expected:
            logger.info("Restarted %d idle worker(s) for training.", expected)
            return True
        if time.monotonic() >= deadline:
            logger.warning(
                "Only %d of %d worker(s) restarted within %ds; training "
                "carries on with less memory freed.",
                finished,
                expected,
                RECYCLE_WAIT_SECONDS,
            )
            return False
        time.sleep(_POLL_SECONDS)


def unload_cached_models():
    """Drop the models this process loaded for document processing.

    For the training worker, which can't restart before training because
    it is the one running it. The next document loads them again.
    """
    GLiNERModelManager.unload_cached()
    SpanCatModelManager.unload_cached()
    PdfLayoutModelManager.unload_cached()
    PresidioEngineProvider.drop_cached_snapshot()
    gc.collect()

    # Only if something already imported it: importing torch here would
    # load it for nothing, and breaks freezegun in the tests.
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


def available_memory():
    """Bytes of RAM available to this process, container limit included.

    Inside a container the host's figure overstates it, so the cgroup's
    limit minus what the cgroup is using wins when it is lower.
    """
    host = psutil.virtual_memory().available
    in_cgroup = _cgroup_available()
    return host if in_cgroup is None else min(host, in_cgroup)


def _cgroup_available():
    """The cgroup's limit minus its working set, or None if unlimited.

    Working set as docker reports it: usage less inactive page cache, which
    the kernel reclaims before it kills anything.
    """
    for limit_file, usage_file, inactive_key in (
        ("memory.max", "memory.current", "inactive_file"),  # cgroup v2
        (
            "memory/memory.limit_in_bytes",
            "memory/memory.usage_in_bytes",
            "total_inactive_file",
        ),  # cgroup v1
    ):
        try:
            limit = (_CGROUP_ROOT / limit_file).read_text().strip()
            usage = int((_CGROUP_ROOT / usage_file).read_text())
        except (OSError, ValueError):
            continue
        # v1 says "no limit" with a huge number rather than "max".
        if limit == "max" or int(limit) >= 1 << 60:
            return None
        stat = Path(_CGROUP_ROOT / usage_file).with_name("memory.stat")
        inactive = _read_stat(stat, inactive_key)
        return max(int(limit) - (usage - inactive), 0)
    return None


def _read_stat(path, key):
    try:
        for line in path.read_text().splitlines():
            name, _, value = line.partition(" ")
            if name == key:
                return int(value)
    except (OSError, ValueError):
        pass
    return 0


def free_memory_for_training(should_stop=None):
    """Restart the other workers, drop this one's models, and log the result."""
    recycle_other_workers(should_stop)
    unload_cached_models()
    logger.info(
        "Available memory before training: %.1f GB.",
        available_memory() / 1024**3,
    )
