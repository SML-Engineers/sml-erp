"""Deleted drafts, so every document number is accounted for (owner, 5 Dec 2026; the
Accountant's answer A6, testing T34).

A GRN or supplier return takes its number when the draft is made, so a deleted draft leaves a
gap in the numbers. The audit log already keeps each deletion (insert-only); the lists show
those drafts as "Deleted draft – by …, when", so an auditor can see where every number went.
"""

from django.db.models import Model

from .access import division_scope
from .models import AuditEvent, User


def deleted(user: User, model: type[Model], *, date_field: str, limit: int = 500) -> list[dict]:
    """The drafts of `model` deleted in the user's divisions, newest first."""
    codes = set(division_scope(user).values_list("code", flat=True))
    rows = []
    events = AuditEvent.objects.filter(
        object_type=model._meta.label_lower, action=AuditEvent.Action.DELETE
    ).select_related("actor")
    for event in events.order_by("-occurred_at", "-id")[: limit * 4]:
        values = {field: old for field, (old, _new) in (event.changes or {}).items()}
        division = str(values.get("division") or "").split(" ")[0]
        if division not in codes or not values.get("number"):
            continue
        rows.append(
            {
                "number": values["number"],
                "date": values.get(date_field),
                "division": division,
                "supplier": values.get("supplier") or "",
                "deleted_by": event.actor.full_name if event.actor else event.actor_email,
                "deleted_at": event.occurred_at,
            }
        )
        if len(rows) == limit:
            break
    return rows
