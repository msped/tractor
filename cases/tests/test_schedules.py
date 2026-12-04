import pydoc
from datetime import datetime, timezone

from django.test import TestCase
from django_q.models import Schedule
from freezegun import freeze_time

from training.tests.base import NetworkBlockerMixin

from ..schedules import DAILY_JOBS, register_schedules


class DailyScheduleTests(NetworkBlockerMixin, TestCase):
    """
    django-q runs only jobs stored as Schedule rows, so the daily jobs have
    to be written to the database: they are, every time migrations run.
    """

    def test_each_daily_job_is_scheduled_after_migrating(self):
        # The test database was built by migrate, which registers them.
        for name, func in [
            (
                "delete_old_cases_daily",
                "cases.tasks.delete_cases_past_retention_date",
            ),
            (
                "delete_original_files_daily",
                "cases.tasks.delete_original_files_past_threshold",
            ),
        ]:
            with self.subTest(name=name):
                schedule = Schedule.objects.get(name=name)
                self.assertEqual(schedule.func, func)
                self.assertEqual(schedule.schedule_type, Schedule.DAILY)
                self.assertTrue(callable(pydoc.locate(schedule.func)))

    def test_registering_again_keeps_one_row_and_its_next_run(self):
        before = dict(Schedule.objects.values_list("name", "next_run"))

        register_schedules()

        for name in DAILY_JOBS:
            with self.subTest(name=name):
                self.assertEqual(Schedule.objects.filter(name=name).count(), 1)
                self.assertEqual(
                    Schedule.objects.get(name=name).next_run, before[name]
                )

    def test_first_run_is_the_next_2am_utc(self):
        Schedule.objects.filter(name__in=DAILY_JOBS).delete()

        for now, expected in [
            (
                "2026-12-04 15:00",
                datetime(2026, 12, 5, 2, tzinfo=timezone.utc),
            ),
            (
                "2026-12-04 01:00",
                datetime(2026, 12, 4, 2, tzinfo=timezone.utc),
            ),
        ]:
            with self.subTest(now=now), freeze_time(now):
                Schedule.objects.filter(name__in=DAILY_JOBS).delete()
                register_schedules()
                for name in DAILY_JOBS:
                    self.assertEqual(
                        Schedule.objects.get(name=name).next_run, expected
                    )
