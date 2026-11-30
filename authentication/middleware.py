from auditlog.middleware import AuditlogMiddleware as BaseAuditlogMiddleware
from django.utils.functional import SimpleLazyObject


class AuditlogMiddleware(BaseAuditlogMiddleware):
    """
    Records the request's user as the audit log actor, including users
    authenticated by DRF.

    The stock middleware reads ``request.user`` before the view runs. DRF
    authenticates JWT and API-key requests inside the view, so at that point
    every API caller is anonymous and every entry is saved without an actor.
    Reading the user lazily, when the first log entry is saved, picks up the
    user DRF set on the underlying request.
    """

    @staticmethod
    def _get_actor(request):
        return SimpleLazyObject(lambda: getattr(request, "user", None))
