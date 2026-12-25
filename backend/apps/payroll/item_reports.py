"""Two payroll reports from SAP's list (owner, 25 Dec 2026):

- **Pay items by month** (SAP's wage type reporter): each earning, deduction and employer
  item (EPF, ETF and APIT among them), then gross and net pay, totalled per pay month over
  the approved payrolls of the user's divisions. Totals only, no person's pay, so the
  Accountant may read it as they read the payroll totals.
- **Leave balances** (SAP's absence quota): for every active employee HR may see, each kind
  of leave granted, taken, waiting for approval and left for the year, as each employee's
  own leave page shows."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Sum

from apps.core.access import division_scope
from apps.core.models import User

from . import employees
from .models import Leave, LeaveGrant, LeaveType, PayrollItem, PayrollLine, PayrollRun

ZERO = Decimal("0")
STATUTORY = (("gross", "Gross pay"), ("net", "Net pay"))
KIND_ORDER = {"earning": 0, "deduction": 1, "employer": 2}


def _month(value: str | None, default: date) -> date:
    try:
        return date.fromisoformat(f"{value}-01") if value else default
    except ValueError:
        return default


def pay_items(user: User, start=None, end=None, division=None) -> dict:
    today = date.today()
    last = _month(end, today.replace(day=1))
    first = _month(start, last.replace(month=1))
    if first > last:
        first, last = last, first
    runs = PayrollRun.objects.filter(
        division__in=division_scope(user),
        status=PayrollRun.Status.APPROVED,
        month__range=(first, last),
    )
    if division:
        runs = runs.filter(division__code=division)
    months = sorted({m.replace(day=1) for m in runs.values_list("month", flat=True)})
    keys = [m.isoformat()[:7] for m in months]
    rows: dict = {}
    for r in (
        PayrollItem.objects.filter(line__run__in=runs)
        .values("code", "name", "kind", "line__run__month")
        .annotate(t=Sum("amount"))
    ):
        row = rows.setdefault(
            (KIND_ORDER.get(r["kind"], 9), r["code"]),
            {
                "code": r["code"],
                "name": r["name"],
                "kind": r["kind"],
                "months": defaultdict(lambda: ZERO),
            },
        )
        row["months"][r["line__run__month"].isoformat()[:7]] += r["t"]
    statutory = []
    sums = (
        PayrollLine.objects.filter(run__in=runs)
        .values("run__month")
        .annotate(**{k: Sum(k) for k, _ in STATUTORY})
    )
    by_month: dict = defaultdict(lambda: defaultdict(lambda: ZERO))
    for s in sums:
        for k, _ in STATUTORY:
            by_month[k][s["run__month"].isoformat()[:7]] += s[k] or ZERO
    for k, name in STATUTORY:
        statutory.append({"code": k.upper(), "name": name, "kind": "total", "months": by_month[k]})
    out = []
    for row in [rows[k] for k in sorted(rows)] + (statutory if keys else []):
        cells = {m: row["months"].get(m, ZERO) for m in keys}
        out.append(
            {
                "code": row["code"],
                "name": row["name"],
                "kind": row["kind"],
                "months": cells,
                "total": sum(cells.values(), ZERO),
            }
        )
    return {"from": first, "to": last, "months": keys, "rows": out}


def leave_balances(user: User, year: int, division=None) -> dict:
    people = employees.visible(user).filter(is_active=True).order_by("number")
    if division:
        people = people.filter(division__code=division)
    people = list(people)
    kinds = list(
        LeaveType.objects.filter(is_active=True)
        .exclude(rule=LeaveType.Rule.UNLIMITED)
        .order_by("code")
    )
    granted = {
        (r["employee"], r["leave_type"]): r["t"]
        for r in LeaveGrant.objects.filter(employee__in=people, year=year)
        .values("employee", "leave_type")
        .annotate(t=Sum("days"))
    }
    used: dict = {}
    for r in (
        Leave.objects.filter(
            employee__in=people,
            start__year=year,
            status__in=(Leave.Status.APPROVED, Leave.Status.APPLIED),
        )
        .values("employee", "leave_type", "status")
        .annotate(t=Sum("days"))
    ):
        used[(r["employee"], r["leave_type"], r["status"])] = r["t"]
    rows = []
    for p in people:
        cells = {}
        for k in kinds:
            g = granted.get((p.pk, k.pk)) or ZERO
            taken = used.get((p.pk, k.pk, Leave.Status.APPROVED)) or ZERO
            pending = used.get((p.pk, k.pk, Leave.Status.APPLIED)) or ZERO
            cells[k.code] = {
                "granted": g,
                "taken": taken,
                "pending": pending,
                "available": g - taken - pending,
            }
        rows.append(
            {
                "number": p.number,
                "name": p.full_name,
                "division": p.division.code,
                "section": p.section.code if p.section else "",
                "leave": cells,
            }
        )
    return {
        "year": year,
        "kinds": [{"code": k.code, "name": k.name} for k in kinds],
        "rows": rows,
    }
