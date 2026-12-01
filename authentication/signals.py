from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.contrib.contenttypes.models import ContentType
from django.dispatch import receiver


@receiver(user_logged_in)
def log_sign_in(sender, request, user, **kwargs):
    LogEntry.objects.log_create(
        user,
        action=LogEntry.Action.ACCESS,
        force_log=True,
        actor=user,
        additional_data={"event": "login"},
    )


@receiver(user_login_failed)
def log_failed_sign_in(sender, credentials, request=None, **kwargs):
    """
    Log a failed sign-in against the account it named, or, when no account
    has that username, against the username itself. ``credentials`` has the
    password already masked by Django; only the username is kept.
    """
    User = get_user_model()
    username = credentials.get(User.USERNAME_FIELD) or ""
    data = {"event": "login_failed"}
    user = User.objects.filter(**{User.USERNAME_FIELD: username}).first()
    if user is not None:
        LogEntry.objects.log_create(
            user,
            action=LogEntry.Action.ACCESS,
            force_log=True,
            additional_data=data,
        )
        return
    LogEntry.objects.create(
        content_type=ContentType.objects.get_for_model(User),
        object_pk="",
        object_repr=username,
        action=LogEntry.Action.ACCESS,
        additional_data=data,
    )
