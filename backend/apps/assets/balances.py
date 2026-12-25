"""Fixed asset balances for a period (owner, 25 Dec 2026, from SAP's AR01): per asset and
per class, cost at the start, additions, disposals and cost at the end; depreciation at the
start, the posted charge of the period, depreciation taken out on disposal, and at the end;
book value at the end. Read from the register and the posted depreciation runs, for the
assets the user may see (Accounting: View, their divisions)."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Sum

from apps.core.models import User

from . import services
from .models import DepreciationLine, DepreciationRun, FixedAsset

ZERO = Decimal("0.00")
KEYS = (
    "cost_start",
    "additions",
    "disposals",
    "cost_end",
    "dep_start",
    "charge",
    "dep_disposed",
    "dep_end",
    "book_end",
)


def _posted(assets, *, before: date | None = None, start=None, end=None) -> dict[int, Decimal]:
    lines = DepreciationLine.objects.filter(
        asset__in=assets, run__status=DepreciationRun.Status.POSTED
    )
    if before is not None:
        lines = lines.filter(run__month_end__lt=before)
    if start is not None:
        lines = lines.filter(run__month_end__gte=start, run__month_end__lte=end)
    return dict(lines.values("asset").annotate(t=Sum("amount")).values_list("asset", "t"))


def asset_balances(user: User, start: date, end: date) -> dict:
    assets = list(
        services.visible(user)
        .filter(acquisition_date__lte=end)
        .exclude(status=FixedAsset.Status.DISPOSED, disposed_on__lt=start)
        .select_related("asset_class", "division")
        .order_by("asset_class__name", "code")
    )
    before = _posted(assets, before=start)
    during = _posted(assets, start=start, end=end)
    rows = []
    for a in assets:
        existed = a.acquisition_date < start
        disposed = (
            a.status == FixedAsset.Status.DISPOSED
            and a.disposed_on is not None
            and start <= a.disposed_on <= end
        )
        dep_start = (a.opening_accumulated + before.get(a.pk, ZERO)) if existed else ZERO
        charge = during.get(a.pk, ZERO)
        if not existed:
            # Bought in the period: its opening depreciation (taken over) arrives with it.
            charge += a.opening_accumulated
        row = {
            "code": a.code,
            "name": a.name,
            "class": a.asset_class.name,
            "division": a.division.code,
            "cost_start": a.cost if existed else ZERO,
            "additions": ZERO if existed else a.cost,
            "disposals": a.cost if disposed else ZERO,
            "dep_start": dep_start,
            "charge": charge,
            "dep_disposed": dep_start + charge if disposed else ZERO,
        }
        row["cost_end"] = row["cost_start"] + row["additions"] - row["disposals"]
        row["dep_end"] = row["dep_start"] + row["charge"] - row["dep_disposed"]
        row["book_end"] = row["cost_end"] - row["dep_end"]
        rows.append(row)
    classes: dict[str, dict] = defaultdict(lambda: {k: ZERO for k in KEYS})
    for r in rows:
        for k in KEYS:
            classes[r["class"]][k] += r[k]
    totals = {k: sum((r[k] for r in rows), ZERO) for k in KEYS}
    return {
        "rows": rows,
        "classes": [{"class": name} | v for name, v in classes.items()],
        "totals": totals,
    }
