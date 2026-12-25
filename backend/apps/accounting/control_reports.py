"""Control reports for the Accountant and the auditors (owner, 25 Dec 2026, from QuickBooks'
lists): entries posted into a month after it was first closed, cancelled and deleted
documents, VAT lines with no tax code, and exchange gains and losses (realised and
unrealised)."""

from datetime import date, datetime
from decimal import Decimal

from django.db.models import Q

from .models import Account, AccountingPeriod, JournalLine

ZERO = Decimal("0.00")
VOIDED = ("cancelled", "rejected", "reversed", "returned")


def closed_month_exceptions(date_from: date, date_to: date) -> list[dict]:
    """Entries dated in a month that had been closed before they were posted: the month
    was reopened, the entry posted, and (usually) closed again. QuickBooks' closing date
    exception report."""
    from apps.core.models import AuditEvent

    first_closed: dict[date, datetime] = {}
    months = {str(p.pk): p.month for p in AccountingPeriod.objects.all()}
    events = AuditEvent.objects.filter(
        object_type="accounting.accountingperiod", event="period_closed"
    ).order_by("occurred_at")
    for e in events:
        month = months.get(str(e.object_id))
        if month and month not in first_closed:
            first_closed[month] = e.occurred_at
    out = []
    lines = (
        JournalLine.objects.filter(entry__entry_date__gte=date_from, entry__entry_date__lte=date_to)
        .select_related("entry", "entry__posted_by", "account")
        .order_by("entry__entry_date", "entry__number", "pk")
    )
    seen = set()
    for line in lines:
        entry = line.entry
        closed = first_closed.get(entry.entry_date.replace(day=1))
        if closed is None or entry.posted_at <= closed or entry.pk in seen:
            continue
        seen.add(entry.pk)
        out.append(
            {
                "entry": entry,
                "first_closed": closed,
                "amount": sum((x.debit for x in entry.lines.all()), ZERO),
            }
        )
    return out


def voided_and_deleted(date_from: date, date_to: date) -> list[dict]:
    """Every document cancelled, rejected, reversed or returned, and every draft deleted,
    from the insert-only audit log: when, by whom, why. QuickBooks' voided/deleted
    transactions report."""
    from apps.core.models import AuditEvent

    found = (
        AuditEvent.objects.filter(occurred_at__date__gte=date_from, occurred_at__date__lte=date_to)
        .filter(Q(action="delete") | Q(changes__status__1__in=list(VOIDED)))
        .exclude(object_type__startswith="core.")
        .exclude(object_type__startswith="auth.")
        .exclude(object_type__startswith="sessions.")
        .order_by("-occurred_at")
    )
    out = []
    for e in found[:5000]:
        status = (e.changes or {}).get("status")
        what = "Deleted" if e.action == "delete" else str(status[-1]).capitalize()
        out.append(
            {
                "when": e.occurred_at,
                "what": what,
                "document": e.object_repr or f"{e.object_type} {e.object_id}",
                "kind": e.object_type.split(".")[-1],
                "by": e.actor_email or "",
                "reason": e.reason,
            }
        )
    return out


def vat_exceptions(date_from: date, date_to: date) -> list[dict]:
    """Issued customer invoice lines and posted supplier invoice lines with no tax code, so
    the Accountant can check each before the VAT return. QuickBooks' "transactions with
    no VAT code"."""
    from apps.purchasing.models import SupplierInvoiceLine
    from apps.sales.models import TaxInvoiceLine

    out = []
    sales = TaxInvoiceLine.objects.filter(
        invoice__invoice_date__gte=date_from,
        invoice__invoice_date__lte=date_to,
        tax_code__isnull=True,
        invoice__status="issued",
    )
    for line in sales.select_related("invoice", "invoice__customer"):
        out.append(
            {
                "date": line.invoice.invoice_date,
                "document": line.invoice.number,
                "party": line.invoice.customer.name,
                "problem": f"Line {line.line_no} has no tax code",
                "amount": line.amount,
            }
        )
    bought = SupplierInvoiceLine.objects.filter(
        invoice__invoice_date__gte=date_from,
        invoice__invoice_date__lte=date_to,
        tax_code__isnull=True,
        invoice__status="posted",
    )
    for line in bought.select_related("invoice", "invoice__supplier"):
        out.append(
            {
                "date": line.invoice.invoice_date,
                "document": f"{line.invoice.number} ({line.invoice.invoice_no})",
                "party": line.invoice.supplier.name,
                "problem": f"Line {line.line_no} has no tax code",
                "amount": line.amount,
            }
        )
    out.sort(key=lambda r: (r["date"], r["document"]))
    return out


def exchange_gains(date_from: date, date_to: date) -> dict:
    """Lines on the exchange gain and loss accounts (realised: settled in another currency)
    and on the unrealised exchange account (month-end revaluations of what is still open),
    each with its entry; gains positive."""
    out = {}
    for roles, title in (
        (("exchange_gain", "exchange_loss"), "Realised"),
        (("unrealised_exchange",), "Unrealised"),
    ):
        accounts = Account.objects.filter(system_role__in=roles)
        lines = (
            JournalLine.objects.filter(
                account__in=accounts,
                entry__entry_date__gte=date_from,
                entry__entry_date__lte=date_to,
            )
            .select_related("entry", "supplier", "customer", "division")
            .order_by("entry__entry_date", "entry__number")
        )
        rows = []
        for x in lines:
            amount = x.credit - x.debit
            party = (x.customer.name if x.customer_id else "") or (
                x.supplier.name if x.supplier_id else ""
            )
            rows.append(
                {
                    "date": x.entry.entry_date,
                    "entry": {"id": x.entry_id, "number": x.entry.number},
                    "narration": x.entry.narration,
                    "party": party,
                    "division": x.division.code if x.division_id else "",
                    "amount": amount,
                }
            )
        out[title.lower()] = {
            "title": title,
            "rows": rows,
            "total": sum((r["amount"] for r in rows), ZERO),
        }
    return out
