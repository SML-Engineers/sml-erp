"""Deleted drafts, so every document number is accounted for (owner, 5 Dec 2026; the
Accountant's answer A6, testing T34; owner, 7 Dec 2026: also supplier invoices, delivery notes
and manual journals).

These documents take their number when the draft is made, so a deleted draft leaves a gap in
the numbers. The audit log keeps each deletion (insert-only); the lists show those drafts as
"Deleted draft – by …, when", so an auditor can see where every number went.
"""

from collections.abc import Callable

from django.db.models import Model

from .access import division_scope
from .models import AuditEvent, User


def _division(values: dict) -> str | None:
    """The division code of a deleted record: its "division" was saved as "IM Plastic …"."""
    return str(values.get("division") or "").split(" ")[0]


def deleted(
    user: User,
    model: type[Model],
    *,
    date_field: str,
    party: Callable[[dict], str] = lambda values: values.get("supplier") or "",
    division: Callable[[dict], str | None] = _division,
    keep: Callable[[dict], bool] = lambda values: True,
    reference: str = "",
    limit: int = 500,
) -> list[dict]:
    """The drafts of `model` deleted in the user's divisions, newest first. `division` gives a
    deleted record's division code (None: a record with no division, such as a journal);
    `keep` may hide more, as the list itself does; `reference` names a field shown as well,
    such as the supplier's own invoice number."""
    codes = set(division_scope(user).values_list("code", flat=True))
    rows = []
    events = AuditEvent.objects.filter(
        object_type=model._meta.label_lower, action=AuditEvent.Action.DELETE
    ).select_related("actor")
    for event in events.order_by("-occurred_at", "-id")[: limit * 4]:
        values = {field: old for field, (old, _new) in (event.changes or {}).items()}
        code = division(values)
        if not values.get("number") or (code is not None and code not in codes):
            continue
        if not keep(values):
            continue
        who = party(values)
        rows.append(
            {
                "number": values["number"],
                "date": values.get(date_field),
                "division": code or "",
                "supplier": who,
                "party": who,
                "reference": values.get(reference) or "" if reference else "",
                "deleted_by": event.actor.full_name if event.actor else event.actor_email,
                "deleted_at": event.occurred_at,
            }
        )
        if len(rows) == limit:
            break
    return rows
