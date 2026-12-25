"""Receivables and sales reports API (owner, 25 Dec 2026, group 2). Sales or Accounting:
View, like the ageing; each report reads only the documents the user may see. Every report
takes ?export=xlsx|pdf for the same rows."""

from datetime import date
from decimal import Decimal

from django.utils import timezone
from rest_framework.response import Response

from apps.core import exports
from apps.core.exports import STRONG, Column
from apps.masters.models import Customer

from . import receivable_reports as rr
from .receivable_views import _day, _Receivables

BUCKET_WORDS = dict(rr.receivables.BUCKETS)


def _text(value):
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return value


def _clean(row: dict) -> dict:
    return {k: _text(v) for k, v in row.items()}


def _total(rows: list[dict], key: str) -> str:
    return f"{sum((r[key] for r in rows), rr.ZERO):.2f}"


def _customer(request) -> Customer | None:
    value = request.query_params.get("customer") or ""
    return Customer.objects.filter(pk=value).first() if value.isdigit() else None


def _range(request) -> tuple[date, date]:
    end = _day(request, "to", timezone.localdate())
    return _day(request, "from", end.replace(day=1)), end


def _answer(request, rows, *, title, subtitle, columns, filename, extra=None, totals=True):
    fmt = (request.query_params.get("export") or "").lower()
    if fmt in exports.FORMATS:
        return exports.response(
            fmt,
            title=title,
            subtitle=subtitle,
            columns=columns,
            rows=rows,
            filename=filename,
            user=request.user,
            totals=totals,
        )
    return Response({"rows": rows} | (extra or {}))


class OpenInvoicesView(_Receivables):
    """?as_at, ?customer, ?overdue=1 (collections: past due, with phone and email)."""

    def get(self, request):
        as_at = _day(request, "as_at", timezone.localdate())
        overdue = request.query_params.get("overdue") == "1"
        found = rr.open_invoices(
            request.user, as_at, customer=_customer(request), overdue_only=overdue
        )
        rows = [_clean(r | {"band": BUCKET_WORDS[r["bucket"]]}) for r in found]
        columns = [
            Column("number", "Invoice"),
            Column("invoice_date", "Date", "date"),
            Column("due_date", "Due", "date"),
            Column("customer", "Customer", width=2),
            *([Column("phone", "Phone"), Column("email", "Email", width=1.6)] if overdue else []),
            Column("band", "Age"),
            Column("days_overdue", "Days overdue", "number"),
            Column("currency", "Cur.", width=0.5),
            Column("open", "Open (currency)", "money"),
            Column("open_lkr", "Open (LKR)", "money"),
        ]
        title = "Collections: overdue invoices" if overdue else "Open invoices by age"
        return _answer(
            request,
            rows,
            title=title,
            subtitle=f"At {as_at:%d/%m/%Y}",
            columns=columns,
            filename="collections" if overdue else "open-invoices",
            extra={"as_at": as_at, "total_lkr": _total(found, "open_lkr")},
        )


class InvoicesAndPaymentsView(_Receivables):
    """?from&to&customer: invoices of the period with what was received against each."""

    KIND = {"receipt": "Receipt", "credit_note": "Credit note", "advance": "Advance set off"}

    def get(self, request):
        start, end = _range(request)
        found = rr.invoices_and_payments(request.user, start, end, _customer(request))
        rows = [
            _clean(r) | {"taken": [_clean(x | {"what": self.KIND[x["kind"]]}) for x in r["taken"]]}
            for r in found
        ]
        flat = []
        for r in rows:
            flat.append(
                {
                    **{k: r[k] for k in ("number", "invoice_date", "customer", "currency")},
                    "total": r["total"],
                    STRONG: True,
                }
            )
            for x in r["taken"]:
                flat.append(
                    {
                        "number": f"  {x['what']} {x['number']}".rstrip(),
                        "invoice_date": x["date"],
                        "paid": x["amount"],
                    }
                )
            flat.append({"number": "  Still open", "open": r["open"]})
        return _answer(
            request,
            flat if (request.query_params.get("export") or "") else rows,
            title="Invoices and payments received",
            subtitle=f"Invoices dated {start:%d/%m/%Y} to {end:%d/%m/%Y}",
            columns=[
                Column("number", "Invoice / payment", width=1.8),
                Column("invoice_date", "Date", "date"),
                Column("customer", "Customer", width=2),
                Column("currency", "Cur.", width=0.5),
                Column("total", "Invoice total", "money"),
                Column("paid", "Paid", "money"),
                Column("open", "Open", "money"),
            ],
            filename="invoices-and-payments",
            totals=False,
        )


class UnbilledDeliveriesView(_Receivables):
    """?as_at: delivered but not yet invoiced."""

    def get(self, request):
        as_at = _day(request, "as_at", timezone.localdate())
        found = rr.unbilled_deliveries(request.user, as_at)
        rows = [_clean(r) for r in found]
        return _answer(
            request,
            rows,
            title="Delivered, not yet invoiced",
            subtitle=f"At {as_at:%d/%m/%Y}; valued at the order price before tax",
            columns=[
                Column("delivery_date", "Delivered", "date"),
                Column("note", "Delivery note"),
                Column("order", "Order"),
                Column("customer", "Customer", width=1.8),
                Column("description", "Description", width=2),
                Column("quantity", "Qty", "number"),
                Column("currency", "Cur.", width=0.5),
                Column("value", "Value", "money"),
                Column("value_lkr", "Value (LKR)", "money"),
                Column("days", "Days waiting", "number"),
            ],
            filename="unbilled-deliveries",
            extra={"as_at": as_at, "total_lkr": _total(found, "value_lkr")},
        )


class SalesByRepView(_Receivables):
    """?from&to&division: invoiced sales per salesperson."""

    def get(self, request):
        start, end = _range(request)
        division = request.query_params.get("division", "")
        rows = [_clean(r) for r in rr.sales_by_rep(request.user, start, end, division)]
        return _answer(
            request,
            rows,
            title="Sales by salesperson",
            subtitle=f"Invoices dated {start:%d/%m/%Y} to {end:%d/%m/%Y}"
            + (f", division {division.upper()}" if division else ""),
            columns=[
                Column("salesperson", "Salesperson", width=2),
                Column("invoices", "Invoices", "number"),
                Column("customers", "Customers", "number"),
                Column("value_lkr", "Sales before tax (LKR)", "money"),
            ],
            filename="sales-by-salesperson",
        )


class DaysToPayView(_Receivables):
    """?from&to: average days to pay per customer, over payments received in the period."""

    def get(self, request):
        start, end = _range(request)
        rows = [_clean(r) for r in rr.days_to_pay(request.user, start, end)]
        return _answer(
            request,
            rows,
            title="Average days to pay",
            subtitle=f"Payments received {start:%d/%m/%Y} to {end:%d/%m/%Y}; weighted by amount",
            columns=[
                Column("customer", "Customer", width=2.2),
                Column("invoices", "Invoices paid", "number"),
                Column("paid_lkr", "Paid (LKR)", "money"),
                Column("terms", "Terms (days)", "number"),
                Column("average_days", "Average days to pay", "number"),
                Column("average_late", "Average days late", "number"),
            ],
            filename="days-to-pay",
            totals=False,
        )


class PriceListView(_Receivables):
    """?customer: the last price invoiced to each customer for each product."""

    def get(self, request):
        customer = _customer(request)
        rows = [_clean(r) for r in rr.price_list(request.user, customer)]
        return _answer(
            request,
            rows,
            title="Customer price list",
            subtitle="Last price invoiced" + (f" to {customer.name}" if customer else ""),
            columns=[
                Column("customer", "Customer", width=1.8),
                Column("product_code", "Code"),
                Column("description", "Description", width=2.4),
                Column("unit", "Unit", width=0.5),
                Column("currency", "Cur.", width=0.5),
                Column("rate", "Price", "money"),
                Column("invoice_date", "Invoiced", "date"),
                Column("invoice", "Invoice"),
            ],
            filename="customer-price-list",
            totals=False,
        )
