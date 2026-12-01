from django.apps import AppConfig


class AuthenticationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "authentication"

    def ready(self):
        from auditlog.registry import auditlog
        from django.contrib.auth import get_user_model

        import authentication.signals  # noqa: F401

        # last_login changes on every sign-in; the password hash is masked so
        # a change is recorded without copying the hash into the log.
        auditlog.register(
            get_user_model(),
            exclude_fields=["last_login"],
            mask_fields=["password"],
        )
