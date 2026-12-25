"""Capacity load (owner, 25 Dec 2026, from SAP's CM01): for each moulding machine and day of
the plan, the minutes planned against the minutes available. Available = the working minutes
of the shifts that have someone rostered for the machine's section that day (as the plan's
own warnings use). Load % = planned ÷ available; planned with nothing available is shown as
over. Read from the production plan, for the machines the user may see on the plan."""

from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum

from apps.core.access import division_scope
from apps.core.models import User
from apps.masters.models import Machine, Section, Shift

from . import plan

HUNDRED = Decimal("100")


def load(user: User, start=None, days=None) -> dict:
    first, count = plan._range(start, days or 14)
    last = first + timedelta(days=count - 1)
    if plan.own_sections_only(user):
        sections = plan.own_sections(user)
    else:
        sections = Section.objects.filter(division__in=division_scope(user))
    machines = list(
        Machine.objects.filter(section__section_type=Section.Type.MOULDING, section__in=sections)
        .exclude(status=Machine.Status.RETIRED)
        .order_by("code")
    )
    planned = defaultdict(int)
    for row in (
        plan.visible(user)
        .filter(day__range=(first, last), machine__in=machines)
        .values("machine", "day")
        .annotate(m=Sum("minutes"))
    ):
        planned[(row["machine"], row["day"])] = row["m"]
    minutes = {s.pk: s.working_minutes for s in Shift.objects.all()}
    crewed = plan._crewed({m.section_id for m in machines}, first, count)
    out_days = [first + timedelta(days=n) for n in range(count)]
    rows = []
    for m in machines:
        cells = []
        total_p = total_a = 0
        for day in out_days:
            available = sum(minutes.get(s, 0) for s in crewed.get((m.section_id, day), ()))
            p = planned.get((m.pk, day), 0)
            total_p += p
            total_a += available
            cells.append(
                {"day": day, "planned": p, "available": available, "load": _pct(p, available)}
            )
        rows.append(
            {
                "machine": m.code,
                "name": m.name,
                "days": cells,
                "planned": total_p,
                "available": total_a,
                "load": _pct(total_p, total_a),
            }
        )
    return {"first": first, "days": out_days, "rows": rows}


def _pct(planned: int, available: int) -> str | None:
    """Planned as a % of available, whole number; None when nothing is planned or available;
    "over" when work is planned with no crewed shift."""
    if not available:
        return "over" if planned else None
    return str((Decimal(planned) * HUNDRED / available).quantize(Decimal("1"), ROUND_HALF_UP))
