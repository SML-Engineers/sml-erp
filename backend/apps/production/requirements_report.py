"""Stock against requirements (owner, 25 Dec 2026, from SAP's MD04): for each material the
released production orders still need, per division: in the main stores, coming (purchase
orders sent and not yet received, and purchase requests sent), still needed by released
orders (their need less what approved shift reports already took), and what is left after
them. A negative balance is a shortage. The orders needing each item are listed, earliest
released first, as the order page claims material. Same figures as the order's own
requirements (P3-06), summed over all released orders."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import F, Sum

from apps.core.models import User
from apps.inventory.models import StockMovement, Store
from apps.purchasing.models import PurchaseOrderLine, PurchaseRequestLine

from . import orders
from .models import OrderBomLine

ZERO = Decimal("0")


def stock_requirements(user: User, division=None, short_only=False) -> list[dict]:
    from .shift_approval import used_by_orders

    released = orders.visible(user).filter(status=orders.St.RELEASED)
    if division:
        released = released.filter(division__code=division)
    lines = list(
        OrderBomLine.objects.filter(order__in=released, component__isnull=False)
        .select_related("component", "order", "order__division")
        .order_by("order__released_at", "order__pk", "seq")
    )
    used = used_by_orders({x.order_id for x in lines})
    need: dict = defaultdict(lambda: ZERO)
    users: dict = defaultdict(list)
    info: dict = {}
    for x in lines:
        key = (x.order.division_id, x.component_id)
        left = max(x.required - used.get((x.order_id, x.component_id), ZERO), ZERO)
        if not left:
            continue
        need[key] += left
        users[key].append({"order": x.order.number, "id": x.order_id, "needed": left})
        info[key] = (x.order.division.code, x.component, x.unit)
    divisions = {d for d, _ in need}
    items = {i for _, i in need}
    stock = {
        (r["store__division_id"], r["item_id"]): r["t"]
        for r in StockMovement.objects.filter(
            item_id__in=items, store__kind=Store.Kind.MAIN, store__division_id__in=divisions
        )
        .values("store__division_id", "item_id")
        .annotate(t=Sum("quantity"))
    }
    coming: dict = defaultdict(lambda: ZERO)
    for r in (
        PurchaseOrderLine.objects.filter(
            item_id__in=items, order__division_id__in=divisions, order__status__in=orders.COMING
        )
        .values("order__division_id", "item_id")
        .annotate(t=Sum(F("quantity") - F("received_quantity")))
    ):
        coming[(r["order__division_id"], r["item_id"])] += max(r["t"] or ZERO, ZERO)
    for r in (
        PurchaseRequestLine.objects.filter(
            item_id__in=items,
            request__division_id__in=divisions,
            request__status__in=orders.REQUESTED,
        )
        .values("request__division_id", "item_id")
        .annotate(t=Sum("quantity"))
    ):
        coming[(r["request__division_id"], r["item_id"])] += r["t"] or ZERO
    out = []
    for key, needed in need.items():
        division_code, item, unit = info[key]
        on_hand = stock.get(key) or ZERO
        balance = on_hand + coming[key] - needed
        if short_only and balance >= 0:
            continue
        out.append(
            {
                "division": division_code,
                "code": item.code,
                "name": item.name,
                "unit": unit,
                "on_hand": on_hand,
                "coming": coming[key],
                "needed": needed,
                "balance": balance,
                "short": balance < 0,
                "orders": users[key],
            }
        )
    out.sort(key=lambda r: (not r["short"], r["division"], r["code"]))
    return out
