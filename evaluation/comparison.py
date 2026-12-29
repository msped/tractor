"""Whether activating a model needs confirming, going by the control set."""

from detection.models import Model

from .models import ControlDocument, ModelScore

# Lower is better for all three.
FIGURES = ("missed", "highlights_missed", "wrongly_marked")


def reason_to_confirm(model):
    """
    How *model* compares with the active one, when an administrator should see
    that before activating it. None when it can simply be activated.

    That's when it's worse on any figure, however little, or when the two
    can't be compared. With no control set, or no other active model, there's
    nothing to compare. It's a warning: the decision is the administrator's.
    """
    active = Model.objects.filter(is_active=True).exclude(pk=model.pk).first()
    control_set = ControlDocument.current_fingerprint()
    if active is None or not control_set:
        return None

    compared = [_describe(m, control_set) for m in (model, active)]
    unscored = [m for m in compared if not _is_current(m["figures"])]
    worse = [] if unscored else _worse_figures(*compared)
    if not unscored and not worse:
        return None
    return {
        "model": compared[0],
        "active": compared[1],
        "worse": worse,
        "not_comparable": _explain(unscored) if unscored else "",
    }


def _describe(model, control_set):
    _, scored = ModelScore.latest_for(model)
    return {
        "name": model.name,
        "is_being_scored": ModelScore.is_live_for(model),
        "figures": scored and scored.summary(control_set),
    }


def _is_current(figures):
    return figures is not None and not figures["out_of_date"]


def _worse_figures(model, active):
    # No figure means nothing was marked or highlighted, so nothing was wrong.
    return [
        key
        for key in FIGURES
        if (model["figures"][key] or 0) > (active["figures"][key] or 0)
    ]


def _explain(unscored):
    if len(unscored) == 2:
        reason = "Neither model has an up-to-date score."
    else:
        reason = f"{unscored[0]['name']} doesn't have an up-to-date score."
    if any(m["is_being_scored"] for m in unscored):
        return f"{reason} Scoring is in progress."
    return reason
