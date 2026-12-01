import copy
from functools import reduce
from operator import or_

from auditlog.diff import model_instance_diff
from auditlog.models import LogEntry
from django.contrib.admin.models import LogEntry as AdminLogEntry
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q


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


def case_audit_entries(case):
    """
    Return filters for every audit entry about ``case`` and its records:
    its documents, redactions, redaction notes, reviews and exports, and the
    training-run links to its documents, including records already deleted.
    The first filter is for auditlog's log, the second for the Django
    admin's change history.

    Call it before the case is deleted. Records are tagged with their case
    or document (``get_additional_data``), which finds the entries of
    records deleted earlier. Entries written before the tagging are matched
    by the ids of the records that still exist.
    """
    from training.models import TrainingRunCaseDoc

    from .models import (
        Case,
        Document,
        Export,
        InternalReview,
        Redaction,
        RedactionContext,
    )

    case_id = str(case.pk)
    document_ct = ContentType.objects.get_for_model(Document)
    document_ids = {
        str(pk) for pk in case.documents.values_list("pk", flat=True)
    } | set(
        LogEntry.objects.filter(
            content_type=document_ct, additional_data__case_id=case_id
        ).values_list("object_pk", flat=True)
    )

    def pks(queryset):
        return queryset.values_list("pk", flat=True)

    record_ids = {
        Case: [case_id],
        Document: document_ids,
        Redaction: pks(Redaction.objects.filter(document__case=case)),
        RedactionContext: pks(
            RedactionContext.objects.filter(redaction__document__case=case)
        ),
        InternalReview: pks(case.reviews.all()),
        Export: pks(case.exports.all()),
        TrainingRunCaseDoc: pks(
            TrainingRunCaseDoc.objects.filter(document__case=case)
        ),
    }
    entries = [
        Q(additional_data__case_id=case_id),
        Q(additional_data__document_id__in=list(document_ids)),
    ]
    admin_entries = []
    for model, ids in record_ids.items():
        ids = [str(pk) for pk in ids]
        content_type = ContentType.objects.get_for_model(model)
        entries.append(Q(content_type=content_type, object_pk__in=ids))
        admin_entries.append(Q(content_type=content_type, object_id__in=ids))
    return reduce(or_, entries), reduce(or_, admin_entries)


def purge_audit_entries(filters):
    """Delete the entries ``case_audit_entries`` matched."""
    entries, admin_entries = filters
    LogEntry.objects.filter(entries).delete()
    AdminLogEntry.objects.filter(admin_entries).delete()


def log_access(instance, event, user):
    """
    Log that ``user`` read ``instance``: ``event`` says how, such as
    ``"view"`` or ``"download"``. Any tags the record puts on its own
    entries (``get_additional_data``) are kept.
    """
    get_tags = getattr(instance, "get_additional_data", None)
    tags = (get_tags() if callable(get_tags) else None) or {}
    LogEntry.objects.log_create(
        instance,
        action=LogEntry.Action.ACCESS,
        force_log=True,
        actor=user,
        additional_data={**tags, "event": event},
    )
