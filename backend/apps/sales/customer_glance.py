"""One customer at a glance (owner, 25 Dec 2026, from the SAP Business One review): what a
salesperson or the accounts office needs when the customer telephones, on one page.

- What the customer owes: open on its invoices, overdue by age band, advances held, the credit
  limit and headroom. Worked out exactly as Receivables and the company snapshot do it
  (receivables.open_items, receivables.advances_held), so the three always agree.
- Open orders (open or partly delivered, as the Open orders report counts them), with the
  deliveries still to make and when they are due.
- Delivery notes: recent ones, and goods delivered but not yet on an issued tax invoice.
- The last price charged for each product, and quotations still waiting for an answer.
- Recent invoices and receipts.

Each part follows the person's own rights and divisions, the same as the list it comes from:
a part they may not see is left out (None), never shown with figures hidden from them.
"""

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounting import snapshot
from apps.core.access import effective_access
from apps.core.models import User
from apps.masters.models import Customer

from . import deliveries, invoices, orders, receipts, receivables, reports, services
from .models import CustomerReceipt, DeliveryNote, DeliveryNoteLine, TaxInvoice, TaxInvoiceLine

ZERO = Decimal("0.00")
RECENT = 10
LAST_PRICES = 25


class GlanceError(Exception):
    pass


def _money(value) -> str:
    return f"{(value or ZERO):.2f}"


def _qty(value: Decimal) -> str:
    return f"{value.normalize():,f}"


def can_view(user: User) -> bool:
    """Sales or Accounting, View: the people who answer a customer's call."""
    access = effective_access(user)
    return access.has("sales", "view") or access.has("accounting", "view")


def _owed(user: User, customer: Customer, today: date) -> dict | None:
    if not receivables.can_view(user):
        return None
    items = receivables.open_items(user, today, customer)
    buckets = {key: ZERO for key, _ in receivables.BUCKETS}
    for item in items:
        buckets[item["bucket"]] += item["open_lkr"]
    open_lkr = sum((i["open_lkr"] for i in items), ZERO)
    overdue = [i for i in items if i["days_overdue"] > 0]
    advances = receivables.advances_held(customer)
    owed = open_lkr - advances
    limit = customer.credit_limit
    return {
        "open_lkr": _money(open_lkr),
        "overdue_lkr": _money(sum((i["open_lkr"] for i in overdue), ZERO)),
        "overdue_count": len(overdue),
        "oldest_days_overdue": max((i["days_overdue"] for i in overdue), default=0),
        "advances_lkr": _money(advances),
        "owed_lkr": _money(owed),
        "credit_limit": None if limit is None else _money(limit),
        # As the snapshot works it out: the limit less open invoices less advances held.
        "headroom_lkr": None if limit is None else _money(limit - owed),
        "over_limit": limit is not None and owed > limit,
        # The company snapshot's figure, over the last 364 days, so the two pages agree.
        "days_to_pay": snapshot.days_to_pay(user, today - timedelta(days=364), today, customer),
        "buckets": [
            {"key": key, "label": label, "amount_lkr": _money(buckets[key])}
            for key, label in receivables.BUCKETS
        ],
        "open_invoices": [
            {
                "id": i["invoice"].pk,
                "number": i["invoice"].number,
                "date": i["invoice"].invoice_date,
                "due_date": i["invoice"].due_date,
                "division": i["invoice"].division.code,
                "total_lkr": _money(i["invoice"].total_lkr),
                "open_lkr": _money(i["open_lkr"]),
                "days_overdue": max(i["days_overdue"], 0),
            }
            for i in items
        ],
    }


def _open_orders(user: User, customer: Customer, today: date) -> dict | None:
    if not effective_access(user).has("sales", "view"):
        return None
    rows = (
        orders.visible(user)
        .filter(customer=customer, status__in=reports.OPEN_ORDERS)
        .select_related("division")
        .order_by("order_date", "id")
    )
    rows = list(rows)
    to_deliver = reports.open_orders(user, customer=str(customer.pk))
    next_due: dict[int, dict] = {}
    for d in to_deliver:  # by due date, so the first one seen is the next
        next_due.setdefault(d["id"], d)
    return {
        "count": len(rows),
        "total_lkr": _money(sum((reports.net_lkr(o) for o in rows), ZERO)),
        "late_count": sum(1 for d in to_deliver if d["overdue"]),
        "rows": [
            {
                "id": o.pk,
                "number": o.number,
                "date": o.order_date,
                "customer_po": o.customer_po,
                "division": o.division.code,
                "status": o.get_status_display(),
                "value_lkr": _money(reports.net_lkr(o)),
                "next_due": next_due[o.pk]["due_date"] if o.pk in next_due else None,
                "late": o.pk in next_due and next_due[o.pk]["overdue"],
            }
            for o in rows
        ],
        "deliveries_due": [
            {
                "order_id": d["id"],
                "order": d["number"],
                "due_date": d["due_date"],
                "item": d["item"],
                "quantity": d["quantity"],
                "status": d["status"],
                "overdue": d["overdue"],
            }
            for d in to_deliver[:RECENT]
        ],
    }


def _deliveries(user: User, customer: Customer) -> dict | None:
    if not deliveries.can_view(user):
        return None
    notes = deliveries.visible(user).filter(order__customer=customer)
    sent = (DeliveryNote.Status.ISSUED, DeliveryNote.Status.RECEIVED)
    waiting = (
        DeliveryNoteLine.objects.filter(note__in=notes.filter(status__in=sent))
        .exclude(invoice_line__invoice__status=TaxInvoice.Status.ISSUED)
        .select_related("order_line__order")
    )
    recent = list(
        notes.exclude(status=DeliveryNote.Status.CANCELLED)
        .select_related("order")
        .order_by("-delivery_date", "-id")[:RECENT]
    )
    invoiced = deliveries.invoiced_notes(n.pk for n in recent)
    return {
        "not_invoiced_lkr": _money(deliveries.value_lkr(waiting)),
        "not_invoiced_notes": len({line.note_id for line in waiting}),
        "recent": [
            {
                "id": n.pk,
                "number": n.number,
                "date": n.delivery_date,
                "order_id": n.order_id,
                "order": n.order.number,
                "status": n.get_status_display(),
                "invoiced": n.pk in invoiced,
            }
            for n in recent
        ],
    }


def _invoices_seen(user: User, customer: Customer):
    return invoices.visible(user).filter(customer=customer, status=TaxInvoice.Status.ISSUED)


def _last_prices(user: User, customer: Customer) -> list[dict] | None:
    """The last price charged for each product, newest first, from issued tax invoices."""
    if not invoices.can_view(user):
        return None
    lines = (
        TaxInvoiceLine.objects.filter(invoice__in=_invoices_seen(user, customer))
        .select_related("invoice", "invoice__currency")
        .order_by("-invoice__invoice_date", "-invoice_id", "line_no")
    )
    found: dict[str, dict] = {}
    times: dict[str, int] = {}
    for line in lines.iterator():
        key = (line.product_code or line.description[:60]).strip().lower()
        times[key] = times.get(key, 0) + 1
        if key in found:
            continue
        if len(found) >= LAST_PRICES:
            continue
        found[key] = {
            "key": key,
            "product": line.product_code,
            "description": line.description[:120],
            "unit": line.unit,
            "unit_price": _money(line.rate),
            "currency": line.invoice.currency.code,
            "quantity": _qty(line.quantity),
            "date": line.invoice.invoice_date,
            "invoice_id": line.invoice_id,
            "invoice": line.invoice.number,
        }
    return [{**row, "times": times[row.pop("key")]} for row in found.values()]


def _quotations(user: User, customer: Customer) -> list[dict] | None:
    if not effective_access(user).has("sales", "view"):
        return None
    rows = (
        services.visible(user)
        .filter(customer=customer, status__in=reports.LIVE)
        .select_related("currency")
        .order_by("-quote_date", "-id")[:RECENT]
    )
    return [
        {
            "id": q.pk,
            "label": q.label,
            "date": q.quote_date,
            "valid_until": q.valid_until,
            "status": reports.STATUS_WORDS.get(q.status, q.get_status_display()),
            "value_lkr": _money(reports.net_lkr(q)),
        }
        for q in rows
    ]


def _recent_invoices(user: User, customer: Customer, owed: dict | None) -> list[dict] | None:
    if not invoices.can_view(user):
        return None
    still_open = {}
    if owed is not None:
        still_open = {row["id"]: row for row in owed["open_invoices"]}
    rows = _invoices_seen(user, customer).order_by("-invoice_date", "-id")[:RECENT]
    return [
        {
            "id": i.pk,
            "number": i.number,
            "date": i.invoice_date,
            "due_date": i.due_date,
            "total_lkr": _money(i.total_lkr),
            "open_lkr": still_open[i.pk]["open_lkr"] if i.pk in still_open else _money(ZERO),
            "overdue": i.pk in still_open and still_open[i.pk]["days_overdue"] > 0,
        }
        for i in rows
    ]


def _recent_receipts(user: User, customer: Customer) -> list[dict] | None:
    if not effective_access(user).has("payments", "view"):
        return None
    rows = (
        receipts.visible(user)
        .filter(customer=customer)
        .exclude(status=CustomerReceipt.Status.REJECTED)
        .order_by("-receipt_date", "-id")[:RECENT]
    )
    return [
        {
            "id": r.pk,
            "number": r.number,
            "date": r.receipt_date,
            "reference": r.reference,
            "amount_lkr": _money(r.amount_lkr),
            "status": r.get_status_display(),
        }
        for r in rows
    ]


def glance(user: User, customer_id: int, today: date | None = None) -> dict:
    if not can_view(user):
        raise PermissionError
    customer = (
        Customer.objects.select_related("currency")
        .prefetch_related("contacts")
        .filter(pk=customer_id)
        .first()
    )
    if customer is None:
        raise GlanceError("Unknown customer.")
    today = today or timezone.localdate()
    main = next((c for c in customer.contacts.all() if c.is_main and c.is_active), None)
    owed = _owed(user, customer, today)
    return {
        "today": today,
        "customer": {
            "id": customer.pk,
            "code": customer.code,
            "name": customer.name,
            "phone": customer.phone,
            "email": customer.email,
            "currency": customer.currency.code if customer.currency_id else "",
            "terms_days": customer.payment_terms_days,
            "credit_limit": None
            if customer.credit_limit is None
            else _money(customer.credit_limit),
            "active": customer.is_active,
            "main_contact": None
            if main is None
            else {"name": main.name, "phone": main.phone, "email": main.email},
        },
        "owed": owed,
        "open_orders": _open_orders(user, customer, today),
        "deliveries": _deliveries(user, customer),
        "last_prices": _last_prices(user, customer),
        "quotations": _quotations(user, customer),
        "recent_invoices": _recent_invoices(user, customer, owed),
        "recent_receipts": _recent_receipts(user, customer),
    }
