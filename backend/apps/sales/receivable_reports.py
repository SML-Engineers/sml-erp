"""Receivables and sales reports from the QuickBooks lists (owner, 25 Dec 2026, group 2):
open invoices (ageing detail), collections, invoices with the payments received against
them, delivered but not invoiced, sales by salesperson, average days to pay, and the
customer price list (last price invoiced). Each reads only the documents the user may see
(invoices.visible, deliveries.visible, receipts.visible). Money is Decimal; LKR at the
invoice's own rate."""

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from apps.core.models import User
from apps.masters.models import Customer

from . import deliveries, invoices, receipts, receivables
from .models import (
    AdvanceSetOff,
    CreditNote,
    CustomerReceipt,
    DeliveryNote,
    DeliveryNoteLine,
    ReceiptAllocation,
    TaxInvoice,
    TaxInvoiceLine,
)
from .reports import net_lkr

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
PAID = (CustomerReceipt.Status.POSTED,)


def _cent(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def open_invoices(
    user: User, as_at: date, *, customer: Customer | None = None, overdue_only: bool = False
) -> list[dict]:
    """Each invoice with something open at `as_at`, oldest first, with its age band; with
    overdue_only, the collections list (past due only, with the customer's phone and email)."""
    out = []
    for item in receivables.open_items(user, as_at, customer):
        if overdue_only and item["days_overdue"] <= 0:
            continue
        inv = item["invoice"]
        out.append(
            {
                "invoice_id": inv.pk,
                "number": inv.number,
                "invoice_date": inv.invoice_date,
                "due_date": inv.due_date,
                "customer_id": inv.customer_id,
                "customer": inv.customer.name,
                "phone": inv.customer.phone,
                "email": inv.customer.email,
                "division": inv.division.code,
                "currency": inv.currency.code,
                "total": inv.total_amount,
                "open": item["open"],
                "open_lkr": item["open_lkr"],
                "days_overdue": max(item["days_overdue"], 0),
                "bucket": item["bucket"],
            }
        )
    return out


def invoices_and_payments(
    user: User, start: date, end: date, customer: Customer | None = None
) -> list[dict]:
    """Invoices issued in the period, each with what was taken off it to date: receipts,
    credit notes and advances set off, and what is still open."""
    rows = invoices.visible(user).filter(
        status=TaxInvoice.Status.ISSUED, invoice_date__gte=start, invoice_date__lte=end
    )
    if customer is not None:
        rows = rows.filter(customer=customer)
    rows = list(
        rows.select_related("customer", "division", "currency").order_by("invoice_date", "id")
    )
    keys = [i.pk for i in rows]
    taken: dict[int, list[dict]] = defaultdict(list)
    allocations = ReceiptAllocation.objects.filter(
        invoice__in=keys, receipt__status__in=PAID
    ).select_related("receipt")
    for a in allocations.order_by("receipt__receipt_date", "pk"):
        taken[a.invoice_id].append(
            {
                "kind": "receipt",
                "number": a.receipt.number,
                "date": a.receipt.receipt_date,
                "amount": a.amount,
            }
        )
    notes = CreditNote.objects.filter(invoice__in=keys, status=CreditNote.Status.APPROVED)
    for n in notes.order_by("credit_date", "pk"):
        taken[n.invoice_id].append(
            {
                "kind": "credit_note",
                "number": n.number,
                "date": n.credit_date,
                "amount": n.total_amount - n.to_advance,
            }
        )
    for s in AdvanceSetOff.objects.filter(invoice__in=keys).order_by("set_off_date", "pk"):
        taken[s.invoice_id].append(
            {"kind": "advance", "number": "", "date": s.set_off_date, "amount": s.amount}
        )
    out = []
    for inv in rows:
        lines = sorted(taken[inv.pk], key=lambda x: x["date"])
        paid = sum((x["amount"] for x in lines), ZERO)
        out.append(
            {
                "invoice_id": inv.pk,
                "number": inv.number,
                "invoice_date": inv.invoice_date,
                "due_date": inv.due_date,
                "customer": inv.customer.name,
                "division": inv.division.code,
                "currency": inv.currency.code,
                "total": inv.total_amount,
                "taken": lines,
                "paid": paid,
                "open": inv.total_amount - paid,
            }
        )
    return out


def unbilled_deliveries(user: User, as_at: date) -> list[dict]:
    """Delivery note lines issued (or signed) on or before `as_at` that no tax invoice
    carries yet, valued at the order's price before tax."""
    notes = deliveries.visible(user).filter(
        status__in=[DeliveryNote.Status.ISSUED, DeliveryNote.Status.RECEIVED],
        delivery_date__lte=as_at,
    )
    lines = (
        DeliveryNoteLine.objects.filter(note__in=notes, invoice_line__isnull=True)
        .select_related(
            "note",
            "note__order",
            "note__order__customer",
            "note__order__division",
            "note__order__currency",
            "order_line",
        )
        .order_by("note__delivery_date", "note__number", "pk")
    )
    out = []
    for x in lines:
        order = x.note.order
        value = _cent(x.quantity * x.order_line.unit_price)
        rate = order.exchange_rate or Decimal("1")
        out.append(
            {
                "delivery_date": x.note.delivery_date,
                "note": x.note.number,
                "note_id": x.note_id,
                "order": order.number,
                "customer": order.customer.name,
                "division": order.division.code,
                "description": x.order_line.description,
                "quantity": x.quantity,
                "unit": x.order_line.unit,
                "unit_price": x.order_line.unit_price,
                "currency": order.currency.code,
                "value": value,
                "value_lkr": _cent(value * rate),
                "days": (as_at - x.note.delivery_date).days,
            }
        )
    return out


def _salesperson(inv: TaxInvoice) -> tuple[int, str]:
    """Who the sale belongs to: the maker of the quotation the order came from, otherwise
    the person who entered the order."""
    order = inv.order
    who = order.quotation.created_by if order.quotation_id else order.created_by
    return who.pk, who.full_name


def sales_by_rep(user: User, start: date, end: date, division: str = "") -> list[dict]:
    """Issued invoices in the period per salesperson: count, value before tax in LKR, and
    their customers."""
    rows = invoices.visible(user).filter(
        status=TaxInvoice.Status.ISSUED, invoice_date__gte=start, invoice_date__lte=end
    )
    if division:
        rows = rows.filter(division__code=division.upper())
    rows = rows.select_related(
        "order", "order__created_by", "order__quotation", "order__quotation__created_by"
    )
    by_rep: dict[int, dict] = {}
    for inv in rows:
        pk, name = _salesperson(inv)
        row = by_rep.setdefault(
            pk,
            {
                "salesperson_id": pk,
                "salesperson": name,
                "invoices": 0,
                "customers": set(),
                "value_lkr": ZERO,
            },
        )
        row["invoices"] += 1
        row["customers"].add(inv.customer_id)
        row["value_lkr"] += net_lkr(inv)
    out = sorted(by_rep.values(), key=lambda r: -r["value_lkr"])
    for r in out:
        r["customers"] = len(r["customers"])
    return out


def days_to_pay(user: User, start: date, end: date) -> list[dict]:
    """Per customer, over payments received in the period: the average days from invoice
    to payment and past the due date, weighted by the amount (LKR) paid."""
    allocations = ReceiptAllocation.objects.filter(
        receipt__in=receipts.visible(user).filter(status__in=PAID),
        receipt__receipt_date__gte=start,
        receipt__receipt_date__lte=end,
        invoice__in=invoices.visible(user),
    ).select_related("receipt", "invoice", "invoice__customer")
    by_customer: dict[int, dict] = {}
    for a in allocations:
        inv = a.invoice
        row = by_customer.setdefault(
            inv.customer_id,
            {
                "customer_id": inv.customer_id,
                "customer": inv.customer.name,
                "amount": ZERO,
                "days": ZERO,
                "late": ZERO,
                "invoices": set(),
                "terms": inv.customer.payment_terms_days,
            },
        )
        weight = a.carrying_lkr or a.amount
        row["amount"] += weight
        row["days"] += weight * (a.receipt.receipt_date - inv.invoice_date).days
        row["late"] += weight * max((a.receipt.receipt_date - inv.due_date).days, 0)
        row["invoices"].add(inv.pk)
    out = []
    for r in sorted(by_customer.values(), key=lambda r: r["customer"].lower()):
        if not r["amount"]:
            continue
        out.append(
            {
                "customer_id": r["customer_id"],
                "customer": r["customer"],
                "invoices": len(r["invoices"]),
                "paid_lkr": r["amount"],
                "average_days": (r["days"] / r["amount"]).quantize(Decimal("0.1")),
                "average_late": (r["late"] / r["amount"]).quantize(Decimal("0.1")),
                "terms": r["terms"],
            }
        )
    return out


def price_list(user: User, customer: Customer | None = None) -> list[dict]:
    """Per customer and product: the last price invoiced, with its date and invoice."""
    lines = TaxInvoiceLine.objects.filter(
        invoice__in=invoices.visible(user).filter(status=TaxInvoice.Status.ISSUED)
    )
    if customer is not None:
        lines = lines.filter(invoice__customer=customer)
    lines = lines.select_related("invoice", "invoice__customer", "invoice__currency").order_by(
        "-invoice__invoice_date", "-invoice_id", "line_no"
    )
    seen = set()
    out = []
    for x in lines[:20000]:
        product = x.product_code or " ".join(x.description.split())[:120]
        key = (x.invoice.customer_id, product.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "customer": x.invoice.customer.name,
                "product_code": x.product_code,
                "description": " ".join(x.description.split())[:200],
                "unit": x.unit,
                "currency": x.invoice.currency.code,
                "rate": x.rate,
                "invoice_date": x.invoice.invoice_date,
                "invoice": x.invoice.number,
            }
        )
    out.sort(key=lambda r: (r["customer"].lower(), r["product_code"], r["description"].lower()))
    return out
