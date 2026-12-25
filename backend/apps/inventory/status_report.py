"""Inventory status (owner, 25 Dec 2026, from the QuickBooks lists, group 4): per item, what
is in the main stores of the user's divisions, what is still to come on purchase orders sent
for approval or later (the shared figures of availability.py), the
two together, and the supplier and price of the last order; also grouped by that supplier.
Values (LKR) only for the people who may see costs."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum

from apps.core.access import division_scope
from apps.core.models import User

from . import availability
from .models import Item, StockMovement, Store

ZERO = Decimal("0")


def _qty(value: Decimal) -> str:
    return f"{value.normalize():f}" if value else "0"


def inventory_status(user: User, *, sees_values: bool, by_supplier: bool = False) -> list[dict]:
    from apps.purchasing import orders
    from apps.purchasing.models import PurchaseOrderLine

    # The shared stock figures (owner, 25 Dec 2026: one calculation for every stock page): on
    # hand is the main stores (goods waiting for QC or rejected are not on hand); on order is
    # purchase orders sent for approval or later, still to be received.
    divisions = list(division_scope(user).values_list("pk", flat=True))
    on_hand: dict[int, tuple[Decimal, Decimal]] = {}
    for (item_id, _), quantity in availability.in_stock(divisions=divisions).items():
        q, v = on_hand.get(item_id, (ZERO, ZERO))
        on_hand[item_id] = (q + quantity, v)
    values = (
        StockMovement.objects.filter(store__division__in=divisions, store__kind=Store.Kind.MAIN)
        .values("item")
        .annotate(value=Sum("value"))
    )
    for r in values:
        if r["item"] in on_hand:
            on_hand[r["item"]] = (on_hand[r["item"]][0], r["value"] or ZERO)
    to_come: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for (item_id, _), quantity in availability.on_order(divisions=divisions).items():
        to_come[item_id] += quantity
    visible = orders.visible(user)
    last: dict[int, PurchaseOrderLine] = {}
    for line in (
        PurchaseOrderLine.objects.filter(order__in=visible)
        .exclude(order__status__in=("draft", "awaiting_approval", "cancelled", "revised"))
        .select_related("order", "order__supplier", "order__currency")
        .order_by("item", "-order__po_date", "-order_id")
    ):
        last.setdefault(line.item_id, line)
    keys = {k for k, (q, _) in on_hand.items() if q} | set(to_come)
    items = Item.objects.in_bulk(keys)
    rows = []
    for pk in keys:
        item = items[pk]
        quantity, value = on_hand.get(pk, (ZERO, ZERO))
        coming = to_come.get(pk, ZERO)
        po = last.get(pk)
        row = {
            "item_id": pk,
            "code": item.code,
            "name": item.name,
            "category": item.get_category_display(),
            "unit": item.unit,
            "on_hand": _qty(quantity),
            "on_order": _qty(coming),
            "available": _qty(quantity + coming),
            "supplier": po.order.supplier.name if po else "",
            "last_order": po.order.number if po else "",
            "last_price": f"{po.order.currency.code} {po.unit_price:,.2f}" if po else "",
        }
        if sees_values:
            row["value"] = f"{value:.2f}"
        rows.append(row)
    if by_supplier:
        rows.sort(key=lambda r: (r["supplier"] == "", r["supplier"].lower(), r["code"]))
    else:
        rows.sort(key=lambda r: r["code"])
    return rows


def supplier_totals(rows: list[dict]) -> list[dict]:
    """Items and stock value per supplier, for the "by supplier" view."""
    out: dict[str, dict] = defaultdict(lambda: {"items": 0, "value": ZERO})
    for r in rows:
        bucket = out[r["supplier"] or "(no order yet)"]
        bucket["items"] += 1
        bucket["value"] += Decimal(r.get("value", "0"))
    return [
        {"supplier": k, "items": v["items"], "value": f"{v['value']:.2f}"} for k, v in out.items()
    ]
