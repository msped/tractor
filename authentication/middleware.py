from ipaddress import ip_address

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

    The address and port come from headers a client can set. One the database
    would refuse is left out, so it can't stop the request or hide the entry.
    """

    @staticmethod
    def _get_remote_addr(request):
        address = BaseAuditlogMiddleware._get_remote_addr(request)
        try:
            return str(ip_address((address or "").strip()))
        except ValueError:
            return None

    @staticmethod
    def _get_remote_port(request):
        port = BaseAuditlogMiddleware._get_remote_port(request)
        return port if port is not None and 0 <= port <= 65535 else None

    @staticmethod
    def _get_actor(request):
        return SimpleLazyObject(lambda: getattr(request, "user", None))
