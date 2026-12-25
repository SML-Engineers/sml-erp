"""Payables reports from the QuickBooks lists (owner, 25 Dec 2026, group 3): what we owe,
bill by bill with its age (ageing detail), and the bills of a period with the payments,
debit notes and advances applied to each. Bills are matched supplier invoices and the
voucher lines paid directly (Phase 1), as in the payables ageing (payables.py); everything
in LKR, limited to the person's divisions."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Q

from apps.core.access import division_scope
from apps.core.models import User
from apps.payments.models import SupplierPayment
from apps.vouchers.models import VoucherLine

from . import payables
from .models import AdvanceSetOff, DebitNote, SupplierInvoice

ZERO = Decimal("0.00")
BUCKET_WORDS = dict(payables.BUCKETS)


def open_bills(user: User, as_at: date) -> list[dict]:
    """Every bill with something owed at `as_at`, oldest first, with its age."""
    return [
        {
            "kind": item["kind"],
            "document": item["document"],
            "link": item["link"],
            "reference": item["reference"],
            "supplier": item["supplier"].name,
            "division": item["division"].code if item["division"] else "",
            "date": item["date"],
            "due_date": item["due_date"],
            "total": item["total"],
            "open": item["open"],
            "days_overdue": max(item["days_overdue"], 0),
            "bucket": item["bucket"],
            "band": BUCKET_WORDS[item["bucket"]],
        }
        for item in payables.open_items(as_at, user=user)
    ]


def _payments(voucher_ids) -> dict[int, list[SupplierPayment]]:
    out: dict[int, list] = defaultdict(list)
    for p in SupplierPayment.objects.filter(voucher_id__in=voucher_ids, cancelled=False).order_by(
        "payment_date", "pk"
    ):
        out[p.voucher_id].append(p)
    return out


def bills_and_payments(user: User, start: date, end: date) -> list[dict]:
    """Bills dated in the period, each with what was applied to it to date: its share of
    each payment of its voucher (payments pay a voucher's lines in proportion), debit notes
    and advances set off, and what is still owed."""
    scope = division_scope(user)
    invoices = list(
        SupplierInvoice.objects.filter(
            status=SupplierInvoice.Status.POSTED,
            invoice_date__gte=start,
            invoice_date__lte=end,
            division__in=scope,
        ).select_related("supplier", "division")
    )
    keys = [i.pk for i in invoices]
    lines = list(
        VoucherLine.objects.filter(voucher__payee__isnull=False, advance_order__isnull=True)
        .filter(voucher__status__in=payables.OWED, voucher__division__in=scope)
        .filter(supplier_invoice__in=keys)
        .select_related("voucher")
    ) + list(
        VoucherLine.objects.filter(
            voucher__payee__isnull=False,
            advance_order__isnull=True,
            supplier_invoice__isnull=True,
            voucher__status__in=payables.OWED,
            voucher__division__in=scope,
        )
        .select_related("voucher", "voucher__payee", "voucher__division")
        .filter(
            Q(invoice_date__gte=start, invoice_date__lte=end)
            | Q(
                invoice_date__isnull=True,
                voucher__voucher_date__gte=start,
                voucher__voucher_date__lte=end,
            )
        )
    )
    paid = _payments({x.voucher_id for x in lines})
    applied: dict[tuple, list[dict]] = defaultdict(list)
    for x in lines:
        key = ("invoice", x.supplier_invoice_id) if x.supplier_invoice_id else ("line", x.pk)
        for p in paid[x.voucher_id]:
            share = payables._part(x.total, p.amount, x.voucher.total_amount)
            if share:
                applied[key].append(
                    {"what": "Payment", "number": p.number, "date": p.payment_date, "amount": share}
                )
    for n in DebitNote.objects.filter(invoice__in=keys):
        applied[("invoice", n.invoice_id)].append(
            {
                "what": "Debit note",
                "number": n.number,
                "date": n.created_at.date(),
                "amount": n.total_lkr,
            }
        )
    for s in AdvanceSetOff.objects.filter(invoice__in=keys):
        applied[("invoice", s.invoice_id)].append(
            {
                "what": "Advance set off",
                "number": "",
                "date": s.created_at.date(),
                "amount": s.amount,
            }
        )
    bills = []
    for inv in invoices:
        bills.append(
            {
                "key": ("invoice", inv.pk),
                "document": inv.number,
                "link": f"/supplier-invoices/{inv.pk}",
                "reference": inv.invoice_no,
                "supplier": inv.supplier.name,
                "date": inv.invoice_date,
                "total": inv.total_lkr,
            }
        )
    for x in lines:
        if x.supplier_invoice_id:
            continue
        bills.append(
            {
                "key": ("line", x.pk),
                "document": x.voucher.number,
                "link": f"/vouchers/{x.voucher_id}",
                "reference": x.invoice_no or x.description,
                "supplier": x.voucher.payee.name,
                "date": x.invoice_date or x.voucher.voucher_date,
                "total": x.total,
            }
        )
    out = []
    for b in sorted(bills, key=lambda b: (b["date"], b["document"])):
        taken = sorted(applied[b.pop("key")], key=lambda a: a["date"])
        done = sum((a["amount"] for a in taken), ZERO)
        out.append(b | {"applied": taken, "paid": done, "open": b["total"] - done})
    return out
