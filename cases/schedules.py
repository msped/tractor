"""
The cases app's recurring jobs.

django-q runs only jobs stored as ``Schedule`` rows; it has no setting for
them. So the rows are written here, from ``post_migrate`` (see
``CasesConfig.ready``), which every deploy's ``migrate`` runs. Each job
checks its own setting when it runs, so the rows always exist and turning a
job off needs only the setting and a worker restart.
"""

from datetime import datetime, time, timedelta

from django.utils import timezone

# name → task path. The name is the key: registering again updates the row.
DAILY_JOBS = {
    "delete_old_cases_daily": "cases.tasks.delete_cases_past_retention_date",
    "delete_original_files_daily": (
        "cases.tasks.delete_original_files_past_threshold"
    ),
}

# name → (task path, every N minutes). These start straight away.
FREQUENT_JOBS = {
    "mark_stalled_processing": ("cases.tasks.mark_stalled_processing", 5),
    # A training run starts the documents it held when it ends; this catches
    # the ones held by a run that was killed before it could.
    "release_waiting_documents": ("cases.tasks.release_waiting_documents", 5),
    # A killed training run leaves its task in django-q's queue, which would
    # start it again about two hours later. This removes it.
    "forget_abandoned_training_run": (
        "training.tasks.forget_abandoned_run",
        5,
    ),
}

# django-q keeps only the newest 250 successful Task rows, so a job running
# hundreds of times a day would push every other task's history out. Its
# successful runs aren't saved; failures still are.
_DONT_SAVE_SUCCESSES = "q_options={'save': False}"

# Daily jobs run at this time (UTC), out of working hours, rather than at
# whatever time the deploy happened.
DAILY_RUN_TIME = time(2, 0)


def _next_daily_run():
    now = timezone.now()
    run = datetime.combine(now.date(), DAILY_RUN_TIME, tzinfo=now.tzinfo)
    return run if run > now else run + timedelta(days=1)


def _ensure(name, first_run, **fields):
    """Create the row, or bring an existing one's fields up to date."""
    from django_q.models import Schedule

    schedule, created = Schedule.objects.get_or_create(
        name=name, defaults={**fields, "next_run": first_run}
    )
    if created:
        return
    changed = [k for k, v in fields.items() if getattr(schedule, k) != v]
    if changed:
        for k in changed:
            setattr(schedule, k, fields[k])
        schedule.save(update_fields=changed)


def register_schedules(**kwargs):
    """
    Make sure each recurring job has its Schedule row. An existing row keeps
    its next run time, so registering again never moves or repeats a run.
    """
    from django_q.models import Schedule

    for name, func in DAILY_JOBS.items():
        _ensure(
            name,
            _next_daily_run(),
            func=func,
            schedule_type=Schedule.DAILY,
        )
    for name, (func, minutes) in FREQUENT_JOBS.items():
        _ensure(
            name,
            timezone.now(),
            func=func,
            schedule_type=Schedule.MINUTES,
            minutes=minutes,
            kwargs=_DONT_SAVE_SUCCESSES,
        )
