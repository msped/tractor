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
    """
    Why *cases* can't be deleted from the Retention Review page, or None if
    they can be. One that has to stay keeps them all.

    That page is for disclosed cases that have reached their retention date.
    One that was never disclosed is deleted from its own page.
    """
    held, undisclosed = [], []
    for case in cases:
        if is_held_for_retention(case):
            held.append(case.case_reference)
        elif not case.exports.exists():
            undisclosed.append(case.case_reference)

    reasons = []
    if held:
        reasons.append(
            "These have been disclosed and haven't reached their retention "
            f"date: {', '.join(sorted(held))}."
        )
    if undisclosed:
        reasons.append(
            "These were never disclosed, so they can only be deleted from "
            f"their own page: {', '.join(sorted(undisclosed))}."
        )
    return " ".join(["No cases were deleted.", *reasons]) if reasons else None
