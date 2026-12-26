"""
When a person may delete a case.

The daily automatic deletion doesn't ask: it only takes cases past their
retention date. That is why these rules aren't part of ``Case.delete()``.
"""

from django.utils import timezone
from django.utils.formats import date_format


def is_held_for_retention(case):
    """True when *case* has been disclosed and its retention date is still to
    come. Whatever its status, it must be kept until then."""
    return (
        case.retention_review_date > timezone.now().date()
        and case.exports.exists()
    )


def delete_refusal(case):
    """
    Why *case* can't be deleted from its own page, or None if it can be.

    A disclosed case is kept until its retention date. One that was never
    disclosed can be deleted once its documents have been.
    """
    if is_held_for_retention(case):
        date = date_format(case.retention_review_date, "j F Y")
        return (
            "This case has been disclosed, so it can't be deleted before its "
            f"retention date, {date}."
        )
    if not case.exports.exists() and case.documents.exists():
        return (
            "This case still has documents. Delete them before deleting the "
            "case."
        )
    return None


def bulk_delete_refusal(cases):
    """Why *cases* can't be deleted together, or None if they can be."""
    held = [
        case.case_reference for case in cases if is_held_for_retention(case)
    ]
    if not held:
        return None
    return (
        "No cases were deleted. These have been disclosed and haven't "
        f"reached their retention date: {', '.join(sorted(held))}."
    )
