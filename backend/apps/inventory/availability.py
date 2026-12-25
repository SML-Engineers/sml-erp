"""Stock free to promise (owner, 25 Dec 2026, from the SAP Business One review, feature 3).

One calculation, per item and division, that every stock figure in the system shares, so the
reorder page, production order shortages, the stock reports and this page never disagree:

- In stock: the division's main stores. Goods waiting for QC (quarantine) and rejected goods
  are shown apart and are never free.
- On order: purchase order lines sent for approval or later and not yet received. Drafts
  nobody has sent do not count (retest round 4).
- Requested: purchase requests sent for approval or approved, not yet made into an order.
- Being made: released production orders and job orders for the part, less what they have
  already put into stock.
- Promised to production: released production orders' material less what approved shift
  reports used, and released jobs' material less what was issued to them (net of returns).
- Promised to sales: open sales order lines, the quantity of the part still to deliver.
- Free = in stock + on order + requested + being made − promised. "Free now" leaves out what
  is still to come: what could leave the shelf today without breaking a promise.

`timeline()` lists the same figures as dated events with a running balance, so Sales can see
from which date a quantity is free. Released orders draw their material now, so production
promises are dated today; a purchase order without a delivery date is dated last.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import F, Sum
from django.utils import timezone

from .models import Item, StockMovement, Store

ZERO = Decimal("0")
FIGURES = (
    "in_stock",
    "waiting_qc",
    "rejected",
    "on_order",
    "requested",
    "being_made",
    "for_production",
    "for_sales",
)

Key = tuple[int, int]  # (item id, division id)

# Statuses, kept here so every caller counts the same documents.
PO_COMING, REQUEST_SENT, SALES_OPEN = (
    ("awaiting_approval", "approved", "partly_received"),
    ("awaiting_approval", "approved"),
    ("open", "partly_delivered"),
)


@dataclass
class Figures:
    in_stock: Decimal = ZERO
    waiting_qc: Decimal = ZERO
    rejected: Decimal = ZERO
    on_order: Decimal = ZERO
    requested: Decimal = ZERO
    being_made: Decimal = ZERO
    for_production: Decimal = ZERO
    for_sales: Decimal = ZERO

    @property
    def coming(self) -> Decimal:
        return self.on_order + self.requested + self.being_made

    @property
    def promised(self) -> Decimal:
        return self.for_production + self.for_sales

    @property
    def free_now(self) -> Decimal:
        return self.in_stock - self.promised

    @property
    def free(self) -> Decimal:
        return self.in_stock + self.coming - self.promised

    def any(self) -> bool:
        return any(getattr(self, name) for name in FIGURES)


@dataclass
class Event:
    """One dated change to what is free: + coming in, − promised."""

    day: date | None
    kind: str  # stock, purchase_order, request, production, job, for_production, for_job, sales
    quantity: Decimal  # signed
    document: str = ""
    link: str = ""
    note: str = ""


def _filter(qs, items, divisions, item_field: str, division_field: str):
    if items is not None:
        qs = qs.filter(**{f"{item_field}__in": list(items)})
    if divisions is not None:
        qs = qs.filter(**{f"{division_field}__in": list(divisions)})
    return qs


def _ids(values) -> set[int] | None:
    if values is None:
        return None
    return {v if isinstance(v, int) else v.pk for v in values}


# --- The building blocks (each returns {(item, division): quantity}) ----------------------


def stock_by_kind(items=None, divisions=None) -> dict[str, dict[Key, Decimal]]:
    """Quantity in the main, quarantine and rejected stores."""
    rows = _filter(StockMovement.objects.all(), items, divisions, "item_id", "store__division_id")
    out: dict[str, dict[Key, Decimal]] = defaultdict(dict)
    for r in rows.values("item_id", "store__division_id", "store__kind").annotate(
        total=Sum("quantity")
    ):
        if r["total"]:
            out[r["store__kind"]][(r["item_id"], r["store__division_id"])] = r["total"]
    return out


def in_stock(items=None, divisions=None) -> dict[Key, Decimal]:
    return stock_by_kind(items, divisions).get(Store.Kind.MAIN, {})


def on_order(items=None, divisions=None) -> dict[Key, Decimal]:
    """Purchase order lines sent for approval or later, still to be received."""
    from apps.purchasing.models import PurchaseOrderLine

    rows = _filter(
        PurchaseOrderLine.objects.filter(order__status__in=PO_COMING),
        items,
        divisions,
        "item_id",
        "order__division_id",
    )
    out = {}
    for r in rows.values("item_id", "order__division_id").annotate(
        total=Sum(F("quantity") - F("received_quantity"))
    ):
        if r["total"] and r["total"] > 0:
            out[(r["item_id"], r["order__division_id"])] = r["total"]
    return out


def requested(items=None, divisions=None) -> dict[Key, Decimal]:
    """Purchase requests sent for approval or approved, not yet made into an order."""
    from apps.purchasing.models import PurchaseRequestLine

    rows = _filter(
        PurchaseRequestLine.objects.filter(request__status__in=REQUEST_SENT),
        items,
        divisions,
        "item_id",
        "request__division_id",
    )
    out = {}
    for r in rows.values("item_id", "request__division_id").annotate(total=Sum("quantity")):
        if r["total"]:
            out[(r["item_id"], r["request__division_id"])] = r["total"]
    return out


def _released_orders(items, divisions, *, item_field: str):
    from apps.production.models import ProductionOrder

    rows = ProductionOrder.objects.filter(status=ProductionOrder.Status.RELEASED)
    if items is not None:
        rows = rows.filter(**{f"{item_field}__in": list(items)}).distinct()
    if divisions is not None:
        rows = rows.filter(division_id__in=list(divisions))
    return rows


def _released_jobs(items, divisions, *, item_field: str):
    from apps.production.models import JobOrder

    rows = JobOrder.objects.filter(status=JobOrder.Status.RELEASED)
    if items is not None:
        rows = rows.filter(**{f"{item_field}__in": list(items)}).distinct()
    if divisions is not None:
        rows = rows.filter(division_id__in=list(divisions))
    return rows


def _order_needs(items, divisions):
    """(order, item, quantity still needed) of released production orders' material."""
    from apps.production.models import OrderBomLine
    from apps.production.shift_approval import used_by_orders

    lines = OrderBomLine.objects.filter(
        order__in=_released_orders(items, divisions, item_field="bom_lines__component_id"),
        component__isnull=False,
    ).select_related("order")
    if items is not None:
        lines = lines.filter(component_id__in=list(items))
    lines = list(lines)
    used = used_by_orders({x.order_id for x in lines}) if lines else {}
    for x in lines:
        left = x.required - used.get((x.order_id, x.component_id), ZERO)
        if left > 0:
            yield x.order, x.component_id, left


def _job_needs(items, divisions):
    """(job, item, quantity still to issue) of released jobs' material."""
    from apps.production import jobs

    for job in _released_jobs(items, divisions, item_field="materials__component_id"):
        issued = jobs.net_issued(job)
        for item_id, allowed in jobs.allowed(job).items():
            if items is not None and item_id not in items:
                continue
            left = allowed - issued.get(item_id, ZERO)
            if left > 0:
                yield job, item_id, left


def for_production(items=None, divisions=None) -> dict[Key, Decimal]:
    out: dict[Key, Decimal] = defaultdict(lambda: ZERO)
    for order, item_id, left in _order_needs(items, divisions):
        out[(item_id, order.division_id)] += left
    for job, item_id, left in _job_needs(items, divisions):
        out[(item_id, job.division_id)] += left
    return dict(out)


def _orders_making(items, divisions):
    """(order, quantity still to come into stock) of released production orders."""
    from apps.production.orders import made_of

    for order in _released_orders(items, divisions, item_field="item_id"):
        left = order.quantity - made_of(order)
        if left > 0:
            yield order, left


def _jobs_making(items, divisions):
    """Released jobs for a part: their pieces go into stock when the job is completed."""
    for job in _released_jobs(items, divisions, item_field="item_id").filter(item__isnull=False):
        yield job, job.quantity


def being_made(items=None, divisions=None) -> dict[Key, Decimal]:
    out: dict[Key, Decimal] = defaultdict(lambda: ZERO)
    for order, left in _orders_making(items, divisions):
        out[(order.item_id, order.division_id)] += left
    for job, left in _jobs_making(items, divisions):
        out[(job.item_id, job.division_id)] += left
    return dict(out)


def _sales_lines(items, divisions):
    """(line, item, quantity still to deliver, pieces per line unit) of open sales orders. A
    set line (PR 394) promises each of its parts, counted part by part as they are delivered."""
    from apps.production.orders import part_for_line
    from apps.sales import deliveries
    from apps.sales.models import SalesOrder

    from .finished import part_for

    orders = SalesOrder.objects.filter(status__in=SALES_OPEN).prefetch_related("lines")
    if divisions is not None:
        orders = orders.filter(division_id__in=list(divisions))
    for order in orders:
        done = deliveries.delivered(order)
        sets = deliveries.set_progress(order)
        for line in order.lines.all():
            if line.is_tooling:
                continue
            if line.pk in sets:
                for row in sets[line.pk]:
                    item = part_for(line, row["part"])
                    if row["left"] <= 0 or item is None:
                        continue
                    if items is not None and item.pk not in items:
                        continue
                    yield line, item.pk, row["left"], row["part"].qty_per_set
                continue
            left = line.quantity - done.get(line.pk, ZERO)
            if left <= 0:
                continue
            part = part_for_line(line)
            if part is None or (items is not None and part.pk not in items):
                continue
            yield line, part.pk, left, Decimal("1")


def for_sales(items=None, divisions=None) -> dict[Key, Decimal]:
    out: dict[Key, Decimal] = defaultdict(lambda: ZERO)
    for line, item_id, left, _ in _sales_lines(items, divisions):
        out[(item_id, line.order.division_id)] += left
    return dict(out)


# --- All together ---------------------------------------------------------------------------


def figures(items=None, divisions=None) -> dict[Key, Figures]:
    """Every figure per (item, division); only pairs with something to show."""
    items, divisions = _ids(items), _ids(divisions)
    out: dict[Key, Figures] = defaultdict(Figures)
    stock = stock_by_kind(items, divisions)
    parts = {
        "in_stock": stock.get(Store.Kind.MAIN, {}),
        "waiting_qc": stock.get(Store.Kind.QUARANTINE, {}),
        "rejected": stock.get(Store.Kind.REJECTED, {}),
        "on_order": on_order(items, divisions),
        "requested": requested(items, divisions),
        "being_made": being_made(items, divisions),
        "for_production": for_production(items, divisions),
        "for_sales": for_sales(items, divisions),
    }
    for name, values in parts.items():
        for key, quantity in values.items():
            setattr(out[key], name, quantity)
    return {k: v for k, v in out.items() if v.any()}


def timeline(item: Item, division) -> tuple[Figures, list[Event]]:
    """The item's figures in one division and the dated events behind them."""
    from apps.production.models import ProductionOrderDue
    from apps.purchasing.models import PurchaseOrderLine, PurchaseRequestLine
    from apps.sales.models import DeliverySchedule

    division_id = division if isinstance(division, int) else division.pk
    items, divisions = {item.pk}, {division_id}
    today = timezone.localdate()
    shown = figures(items, divisions).get((item.pk, division_id), Figures())
    events = [Event(today, "stock", shown.in_stock)]

    for line in PurchaseOrderLine.objects.filter(
        item=item, order__division_id=division_id, order__status__in=PO_COMING
    ).select_related("order"):
        left = line.quantity - line.received_quantity
        if left > 0:
            events.append(
                Event(
                    line.order.delivery_date,
                    "purchase_order",
                    left,
                    line.order.number,
                    f"/purchase-orders/{line.order_id}",
                    line.order.get_status_display(),
                )
            )
    for line in PurchaseRequestLine.objects.filter(
        item=item, request__division_id=division_id, request__status__in=REQUEST_SENT
    ).select_related("request"):
        events.append(
            Event(
                line.request.needed_by,
                "request",
                line.quantity,
                line.request.number,
                f"/purchase-requests/{line.request_id}",
                line.request.get_status_display(),
            )
        )
    for order, left in _orders_making(items, divisions):
        # What has been made counts against the earliest due dates first.
        made = order.quantity - left
        for due in ProductionOrderDue.objects.filter(order=order).order_by("due_date", "id"):
            part = min(due.quantity, max(due.quantity - made, ZERO))
            made = max(made - due.quantity, ZERO)
            if part > 0:
                events.append(
                    Event(
                        due.due_date,
                        "production",
                        part,
                        order.number,
                        f"/production-orders/{order.pk}",
                    )
                )
    for job, left in _jobs_making(items, divisions):
        events.append(Event(job.due_date, "job", left, job.number, f"/job-orders/{job.pk}"))
    for order, _, left in _order_needs(items, divisions):
        events.append(
            Event(today, "for_production", -left, order.number, f"/production-orders/{order.pk}")
        )
    for job, _, left in _job_needs(items, divisions):
        events.append(Event(today, "for_job", -left, job.number, f"/job-orders/{job.pk}"))
    for line, _, left, per in _sales_lines(items, divisions):
        # Deliveries so far count against the earliest scheduled dates first (in pieces: a
        # set's schedule is in sets, each needing `per` pieces of the part).
        done = line.quantity * per - left
        scheduled = list(DeliverySchedule.objects.filter(line=line).order_by("due_date", "seq"))
        if not scheduled:
            scheduled = [DeliverySchedule(due_date=today, quantity=line.quantity)]
        for row in scheduled:
            pieces = row.quantity * per
            part = min(pieces, max(pieces - done, ZERO))
            done = max(done - pieces, ZERO)
            if part > 0:
                events.append(
                    Event(
                        max(row.due_date, today),
                        "sales",
                        -part,
                        line.order.number,
                        f"/sales-orders/{line.order_id}",
                        line.order.customer.name,
                    )
                )
    # Today first (stock, then what is promised), then by date; undated last. On one day,
    # promises come before arrivals, so the balance never looks better than it is.
    events.sort(
        key=lambda e: (
            e.day is None,
            e.day or date.max,
            e.kind != "stock",
            e.quantity > 0,
        )
    )
    return shown, events


def promise_date(events: list[Event], quantity: Decimal) -> date | None | bool:
    """The first date from which `quantity` stays free, given the events in order: False when
    it never is (even with everything that is coming), None when only undated arrivals make it
    free."""
    balance = ZERO
    answer: date | None | bool = False
    for event in events:
        balance += event.quantity
        if balance < quantity:
            answer = False
        elif answer is False:
            answer = event.day
    return answer
