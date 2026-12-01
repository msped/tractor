import copy

from auditlog.diff import model_instance_diff
from auditlog.models import LogEntry


def log_bulk_update(before, fields):
    """
    Write the audit entries for a queryset ``update()``.

    A queryset update sends no model signals, so auditlog never sees it.
    ``before`` holds the instances as they were before the update, and
    ``fields`` maps each updated field to its new value. Each instance whose
    values changed gets one UPDATE entry, in the same format auditlog uses for
    a save. The entries are saved one by one so the request's actor is set on
    each, as it is for a save.
    """
    for old in before:
        new = copy.copy(old)
        for name, value in fields.items():
            setattr(new, name, value)
        changes = model_instance_diff(old, new, fields_to_check=fields.keys())
        if changes:
            LogEntry.objects.log_create(
                new, action=LogEntry.Action.UPDATE, changes=changes
            )
