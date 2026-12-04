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

# Daily jobs run at this time (UTC), out of working hours, rather than at
# whatever time the deploy happened.
DAILY_RUN_TIME = time(2, 0)


def _next_daily_run():
    now = timezone.now()
    run = datetime.combine(now.date(), DAILY_RUN_TIME, tzinfo=now.tzinfo)
    return run if run > now else run + timedelta(days=1)


def register_schedules(**kwargs):
    """
    Make sure each recurring job has its Schedule row. An existing row keeps
    its next run time, so registering again never moves or repeats a run.
    """
    from django_q.models import Schedule

    for name, func in DAILY_JOBS.items():
        schedule, created = Schedule.objects.get_or_create(
            name=name,
            defaults={
                "func": func,
                "schedule_type": Schedule.DAILY,
                "next_run": _next_daily_run(),
            },
        )
        if not created and (
            schedule.func != func or schedule.schedule_type != Schedule.DAILY
        ):
            schedule.func = func
            schedule.schedule_type = Schedule.DAILY
            schedule.save(update_fields=["func", "schedule_type"])
