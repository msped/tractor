from django.apps import AppConfig


class CasesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "cases"

    def ready(self):
        from django.db.models.signals import post_migrate

        import cases.signals  # noqa: F401

        from .schedules import register_schedules

        post_migrate.connect(register_schedules, sender=self)
