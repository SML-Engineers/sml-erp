"""Custom report builder (backlog P2-26, spec 7A).

- A report starts from a data source (journal lines, vouchers, customer tax invoices,
  supplier invoices, stock movements, payroll lines) or from a ready-made one built on them.
  The person chooses the columns and their order, filters, a grouping with subtotals, the sort, and
  optionally period columns: one measure spread over months or divisions.
- Every run goes through the same visibility as the module's own pages: a source needs its
  area (e.g. Sales for invoices) and only the person's divisions are read. Payroll lines
  (P2B-13) are only for HR and the Director, approved payrolls only. A report shared
  with a role shows each person only what their own access allows.
- Reports are saved by name, kept private or shared with a role, exported to Excel or PDF and
  emailed (the "report" message of Settings → Document email) with the Excel file attached.
"""

import json
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db.models import F, QuerySet, Sum
from django.db.models.functions import TruncMonth

from apps.core.access import division_scope, effective_access, filter_by_division
from apps.core.models import User

MAX_ROWS = 5000
ZERO = Decimal("0")


class ReportError(Exception):
    pass


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    path: str
    kind: str = "text"  # text, date, money, number


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    area: str | tuple  # one area, or several of which any one will do
    date_field: str
    fields: tuple
    division_field: str = "division__code"
    # A further check beyond the area (payroll: HR and the Director only).
    allowed: object = None

    def field(self, key: str) -> Field:
        for f in self.fields:
            if f.key == key:
                return f
        raise ReportError(f"{self.label} has no column {key!r}.")


# --- Data sources ----------------------------------------------------------------------------


def _journal_lines(user: User) -> QuerySet:
    from .models import JournalLine

    return filter_by_division(JournalLine.objects.all(), user)


def _vouchers(user: User) -> QuerySet:
    from apps.vouchers import services

    return services.visible(user)


def _sales_invoices(user: User) -> QuerySet:
    from apps.sales import invoices

    return invoices.visible(user).exclude(status="draft")


def _supplier_invoices(user: User) -> QuerySet:
    from apps.purchasing import invoices

    return invoices.visible(user)


def _stock(user: User) -> QuerySet:
    from apps.inventory.models import StockMovement

    return StockMovement.objects.filter(division__in=division_scope(user))


def _payroll_lines(user: User) -> QuerySet:
    from apps.payroll import employees
    from apps.payroll.models import PayrollLine, PayrollRun

    return PayrollLine.objects.filter(
        run__status=PayrollRun.Status.APPROVED, employee__in=employees.visible(user)
    )


def _hours():
    """Hours between started_at and ended_at, for a source's rows (P3-20)."""
    from django.db.models import DecimalField, DurationField, ExpressionWrapper
    from django.db.models.functions import Cast, Extract

    span = ExpressionWrapper(F("ended_at") - F("started_at"), output_field=DurationField())
    return Cast(Extract(span, "epoch") / 3600, DecimalField(max_digits=12, decimal_places=2))


def _moulding_runs(user: User) -> QuerySet:
    from django.db.models import IntegerField, OuterRef, Subquery
    from django.db.models.functions import Coalesce

    from apps.production.models import MouldingRun, RejectEntry
    from apps.production.plan import work_sections

    rejected = (
        RejectEntry.objects.filter(run=OuterRef("pk"))
        .values("run")
        .annotate(t=Sum("quantity"))
        .values("t")
    )
    return MouldingRun.objects.filter(
        report__status="approved", report__section__in=work_sections(user)
    ).annotate(
        hours=_hours(),
        shot_count=F("end_counter") - F("start_counter"),
        rejected=Coalesce(Subquery(rejected, output_field=IntegerField()), 0),
    )


def _downtime(user: User) -> QuerySet:
    from apps.production.models import DowntimeEntry
    from apps.production.plan import work_sections

    return DowntimeEntry.objects.filter(
        report__status="approved", report__section__in=work_sections(user)
    ).annotate(hours=_hours())


def _job_cards(user: User) -> QuerySet:
    from apps.production.models import JobCardEntry
    from apps.production.plan import work_sections

    return JobCardEntry.objects.filter(
        report__status="approved", report__section__in=work_sections(user)
    ).annotate(hours=_hours())


def _order_costs(user: User) -> QuerySet:
    from django.db.models.functions import Coalesce

    from apps.production.models import OrderCost

    return OrderCost.objects.filter(division__in=division_scope(user)).annotate(
        order_number=Coalesce("job__number", "production_order__number"),
        part=Coalesce("job__item__code", "production_order__item__code"),
    )


def _closed_orders(user: User) -> QuerySet:
    from django.db.models.functions import Coalesce

    from apps.production.models import OrderClose

    return OrderClose.objects.filter(division__in=division_scope(user)).annotate(
        order_number=Coalesce("job__number", "production_order__number"),
        customer=Coalesce(
            "job__sales_line__order__customer__name",
            "production_order__sales_line__order__customer__name",
        ),
    )


def _sees_costs(user: User) -> bool:
    from apps.production import costs

    return costs.can_see(user)


def _sees_payroll(user: User) -> bool:
    from apps.payroll import employees

    return employees.can_view(user)


SOURCES = {
    "journal_lines": Source(
        "journal_lines",
        "Journal lines (the ledger)",
        "financial_reports",
        "entry__entry_date",
        (
            Field("date", "Date", "entry__entry_date", "date"),
            Field("entry", "Entry", "entry__number"),
            Field("narration", "Narration", "entry__narration"),
            Field("source", "Posted by", "entry__source_type"),
            Field("account_number", "Account no.", "account__number"),
            Field("account", "Account", "account__name"),
            Field("account_type", "Account type", "account__account_type"),
            Field("division", "Division", "division__code"),
            Field("supplier", "Supplier", "supplier__name"),
            Field("customer", "Customer", "customer__name"),
            Field("description", "Description", "description"),
            Field("debit", "Debit", "debit", "money"),
            Field("credit", "Credit", "credit", "money"),
        ),
    ),
    "vouchers": Source(
        "vouchers",
        "Payment vouchers",
        "vouchers",
        "voucher_date",
        (
            Field("date", "Date", "voucher_date", "date"),
            Field("number", "Voucher", "number"),
            Field("type", "Type", "voucher_type__name"),
            Field("division", "Division", "division__code"),
            Field("payee", "Payee", "payee__name"),
            Field("description", "Description", "description"),
            Field("status", "Status", "status"),
            Field("amount", "Amount", "total_amount", "money"),
            Field("wht", "WHT", "wht_total", "money"),
        ),
    ),
    "sales_invoices": Source(
        "sales_invoices",
        "Customer tax invoices",
        "sales",
        "invoice_date",
        (
            Field("date", "Date", "invoice_date", "date"),
            Field("due", "Due date", "due_date", "date"),
            Field("number", "Invoice", "number"),
            Field("customer", "Customer", "customer__name"),
            Field("division", "Division", "division__code"),
            Field("currency", "Currency", "currency__code"),
            Field("status", "Status", "status"),
            Field("amount", "Total (currency)", "total_amount", "money"),
            Field("tax", "Tax (currency)", "tax_total", "money"),
            Field("amount_lkr", "Total (LKR)", "total_lkr", "money"),
        ),
    ),
    "supplier_invoices": Source(
        "supplier_invoices",
        "Supplier invoices",
        "vouchers",
        "invoice_date",
        (
            Field("date", "Date", "invoice_date", "date"),
            Field("due", "Due date", "due_date", "date"),
            Field("number", "Our number", "number"),
            Field("invoice_no", "Supplier's number", "invoice_no"),
            Field("supplier", "Supplier", "supplier__name"),
            Field("division", "Division", "division__code"),
            Field("currency", "Currency", "currency__code"),
            Field("status", "Status", "status"),
            Field("amount", "Total (currency)", "total_amount", "money"),
            Field("amount_lkr", "Total (LKR)", "total_lkr", "money"),
        ),
    ),
    "stock_movements": Source(
        "stock_movements",
        "Stock movements",
        "stores",
        "movement_date",
        (
            Field("date", "Date", "movement_date", "date"),
            Field("item_code", "Item code", "item__code"),
            Field("item", "Item", "item__name"),
            Field("store", "Store", "store__code"),
            Field("division", "Division", "division__code"),
            Field("kind", "Movement", "kind"),
            Field("lot", "Lot", "lot_no"),
            Field("quantity", "Quantity", "quantity", "number"),
            Field("value", "Value (LKR)", "value", "money"),
        ),
    ),
    "payroll_lines": Source(
        "payroll_lines",
        "Payroll (approved, one line per employee and month)",
        "hr_payroll",
        "run__month",
        (
            Field("month", "Pay month", "run__month", "date"),
            Field("payroll", "Payroll", "run__number"),
            Field("division", "Division", "run__division__code"),
            Field("section", "Section", "employee__section__name"),
            Field("number", "Employee no", "employee__number"),
            Field("employee", "Employee", "employee__full_name"),
            Field("designation", "Designation", "employee__designation"),
            Field("category", "Category", "employee__category"),
            Field("days", "Days employed", "days_employed", "number"),
            Field("basic", "Basic", "basic", "money"),
            Field("gross", "Gross pay", "gross", "money"),
            Field("epf_employee", "EPF 8%", "epf_employee", "money"),
            Field("epf_employer", "EPF 12%", "epf_employer", "money"),
            Field("etf", "ETF 3%", "etf", "money"),
            Field("apit", "APIT", "apit", "money"),
            Field("deductions", "Other deductions", "deductions", "money"),
            Field("net", "Net pay", "net", "money"),
        ),
        division_field="run__division__code",
        allowed=_sees_payroll,
    ),
}
# P3-20: production sources. Shift-report figures in the person's sections; money only for
# those who see order costs.
PRODUCTION_SOURCES = {
    "moulding_runs": Source(
        "moulding_runs",
        "Moulding runs (approved shift reports)",
        "production_approvals",
        "report__day",
        (
            Field("date", "Day", "report__day", "date"),
            Field("section", "Section", "report__section__code"),
            Field("shift", "Shift", "report__shift__code"),
            Field("machine", "Machine", "machine__code"),
            Field("mould", "Mould", "mould__code"),
            Field("order", "Production order", "order__number"),
            Field("part", "Part", "order__item__code"),
            Field("good", "Good pieces", "good_quantity", "number"),
            Field("rejected", "Rejected pieces", "rejected", "number"),
            Field("shots", "Shots", "shot_count", "number"),
            Field("hours", "Run hours", "hours", "number"),
            Field("cycle", "Actual cycle (s)", "actual_cycle_s", "number"),
        ),
        division_field="report__section__division__code",
    ),
    "downtime": Source(
        "downtime",
        "Downtime (approved shift reports)",
        "production_approvals",
        "report__day",
        (
            Field("date", "Day", "report__day", "date"),
            Field("section", "Section", "report__section__code"),
            Field("shift", "Shift", "report__shift__code"),
            Field("machine", "Machine", "machine__code"),
            Field("reason", "Reason", "reason__name"),
            Field("hours", "Hours", "hours", "number"),
            Field("remarks", "Remarks", "remarks"),
        ),
        division_field="report__section__division__code",
    ),
    "job_cards": Source(
        "job_cards",
        "Job card entries (approved shift reports)",
        "production_approvals",
        "report__day",
        (
            Field("date", "Day", "report__day", "date"),
            Field("section", "Section", "report__section__code"),
            Field("machine", "Machine", "machine__code"),
            Field("job", "Job", "job__number"),
            Field("part", "Part", "job__item__code"),
            Field("operation", "Operation", "operation__name"),
            Field("completed", "Completed", "completed", "number"),
            Field("rejected", "Rejected", "rejected", "number"),
            Field("hours", "Hours", "hours", "number"),
        ),
        division_field="report__section__division__code",
    ),
    "order_costs": Source(
        "order_costs",
        "Order costs (job and production orders)",
        "job_profitability",
        "day",
        (
            Field("date", "Day", "day", "date"),
            Field("division", "Division", "division__code"),
            Field("order", "Order", "order_number"),
            Field("part", "Part", "part"),
            Field("element", "Cost element", "element"),
            Field("description", "Source", "description"),
            Field("quantity", "Quantity", "quantity", "number"),
            Field("amount", "Amount (LKR)", "amount", "money"),
        ),
        allowed=_sees_costs,
    ),
    "closed_orders": Source(
        "closed_orders",
        "Closed orders (final reports)",
        "job_profitability",
        "closed_at",
        (
            Field("date", "Closed", "closed_at", "date"),
            Field("division", "Division", "division__code"),
            Field("order", "Order", "order_number"),
            Field("customer", "Customer", "customer"),
            Field("part", "Part", "item__code"),
            Field("revenue", "Revenue (LKR)", "revenue", "money"),
            Field("cost", "Cost (LKR)", "cost", "money"),
            Field("margin", "Margin (LKR)", "margin", "money"),
            Field("variance", "Variance from estimate (LKR)", "variance", "money"),
        ),
        allowed=_sees_costs,
    ),
}
SOURCES.update(PRODUCTION_SOURCES)


# --- More business documents (report builder part 2, owner 25 Dec 2026) ----------------------
# Each reads through the module's own visibility, as on its pages.


def _lkr(amount: str, rate: str):
    """A document line's amount in LKR at its document's exchange rate, to the cent."""
    from django.db.models import DecimalField, ExpressionWrapper
    from django.db.models.functions import Round

    return Round(
        ExpressionWrapper(
            F(amount) * F(rate), output_field=DecimalField(max_digits=30, decimal_places=8)
        ),
        2,
        output_field=DecimalField(max_digits=18, decimal_places=2),
    )


def _quotations(user: User) -> QuerySet:
    from apps.sales import services

    return services.visible(user)


def _sales_order_lines(user: User) -> QuerySet:
    from django.db.models import DecimalField, OuterRef, Subquery
    from django.db.models.functions import Coalesce

    from apps.sales import orders
    from apps.sales.deliveries import COUNTED
    from apps.sales.models import DeliveryNoteLine, SalesOrderLine

    delivered = (
        DeliveryNoteLine.objects.filter(order_line=OuterRef("pk"), note__status__in=COUNTED)
        .values("order_line")
        .annotate(t=Sum("quantity"))
        .values("t")
    )
    qty = DecimalField(max_digits=18, decimal_places=3)
    return (
        SalesOrderLine.objects.filter(order__in=orders.visible(user))
        .annotate(
            delivered_qty=Coalesce(Subquery(delivered, output_field=qty), ZERO, output_field=qty),
            amount_lkr=_lkr("total", "order__exchange_rate"),
        )
        .annotate(to_deliver=F("quantity") - F("delivered_qty"))
    )


def _delivery_lines(user: User) -> QuerySet:
    from apps.sales import deliveries
    from apps.sales.models import DeliveryNoteLine

    return DeliveryNoteLine.objects.filter(note__in=deliveries.visible(user))


def _customer_receipts(user: User) -> QuerySet:
    from django.db.models import OuterRef, Subquery

    from apps.sales import receipts
    from apps.sales.models import ReceiptAllocation

    first_division = ReceiptAllocation.objects.filter(receipt=OuterRef("pk")).order_by("pk")
    return receipts.visible(user).annotate(
        division_code=Subquery(first_division.values("invoice__division__code")[:1])
    )


def _po_lines(user: User) -> QuerySet:
    from apps.purchasing import orders
    from apps.purchasing.models import PurchaseOrderLine

    return PurchaseOrderLine.objects.filter(order__in=orders.visible(user)).annotate(
        to_come=F("quantity") - F("received_quantity"),
        amount_lkr=_lkr("total", "order__exchange_rate"),
    )


def _purchase_request_lines(user: User) -> QuerySet:
    from apps.purchasing import requests
    from apps.purchasing.models import PurchaseRequestLine

    return PurchaseRequestLine.objects.filter(request__in=requests.visible(user))


def _production_orders(user: User) -> QuerySet:
    from django.db.models import DecimalField, OuterRef, Subquery
    from django.db.models.functions import Coalesce, Greatest

    from apps.production import orders
    from apps.production.models import ProductionReceipt

    made = (
        ProductionReceipt.objects.filter(order=OuterRef("pk"), undone=False, item=OuterRef("item"))
        .values("order")
        .annotate(t=Sum("quantity"))
        .values("t")
    )
    qty = DecimalField(max_digits=18, decimal_places=3)
    return (
        orders.visible(user)
        .annotate(made=Coalesce(Subquery(made, output_field=qty), ZERO, output_field=qty))
        .annotate(to_make=Greatest(F("quantity") - F("made"), ZERO, output_field=qty))
    )


def _grn_lines(user: User) -> QuerySet:
    from apps.inventory import receipts
    from apps.inventory.models import GoodsReceiptLine

    return GoodsReceiptLine.objects.filter(receipt__in=receipts.visible(user))


def _inspections(user: User) -> QuerySet:
    from apps.inventory import inspections

    return inspections.visible(user)


def _fixed_assets(user: User) -> QuerySet:
    from django.db.models import DecimalField, OuterRef, Subquery
    from django.db.models.functions import Coalesce

    from apps.assets import services
    from apps.assets.models import DepreciationLine, DepreciationRun

    posted = (
        DepreciationLine.objects.filter(
            asset=OuterRef("pk"), run__status=DepreciationRun.Status.POSTED
        )
        .values("asset")
        .annotate(t=Sum("amount"))
        .values("t")
    )
    money = DecimalField(max_digits=18, decimal_places=2)
    return (
        services.visible(user)
        .annotate(
            accumulated=F("opening_accumulated")
            + Coalesce(Subquery(posted, output_field=money), ZERO, output_field=money)
        )
        .annotate(book_value=F("cost") - F("accumulated"))
    )


MORE_SOURCES = {
    "quotations": Source(
        "quotations",
        "Quotations",
        "sales",
        "quote_date",
        (
            Field("date", "Date", "quote_date", "date"),
            Field("valid_until", "Valid until", "valid_until", "date"),
            Field("number", "Quotation", "number"),
            Field("revision", "Revision", "revision", "number"),
            Field("customer", "Customer", "customer__name"),
            Field("division", "Division", "division__code"),
            Field("salesperson", "Salesperson", "created_by__full_name"),
            Field("status", "Status", "status"),
            Field("reason", "Won / lost reason", "outcome_reason"),
            Field("currency", "Currency", "currency__code"),
            Field("amount", "Total (currency)", "total_amount", "money"),
            Field("amount_lkr", "Total (LKR)", "total_lkr", "money"),
        ),
    ),
    "sales_order_lines": Source(
        "sales_order_lines",
        "Sales order lines",
        "sales",
        "order__order_date",
        (
            Field("date", "Order date", "order__order_date", "date"),
            Field("order", "Sales order", "order__number"),
            Field("customer", "Customer", "order__customer__name"),
            Field("customer_po", "Customer's PO", "order__customer_po"),
            Field("division", "Division", "order__division__code"),
            Field("salesperson", "Salesperson", "order__created_by__full_name"),
            Field("status", "Status", "order__status"),
            Field("description", "Description", "description"),
            Field("drawing", "Drawing no.", "drawing_no"),
            Field("quantity", "Quantity ordered", "quantity", "number"),
            Field("delivered", "Delivered", "delivered_qty", "number"),
            Field("to_deliver", "Still to deliver", "to_deliver", "number"),
            Field("unit_price", "Unit price", "unit_price", "money"),
            Field("currency", "Currency", "order__currency__code"),
            Field("amount", "Line total (currency)", "total", "money"),
            Field("amount_lkr", "Line total (LKR)", "amount_lkr", "money"),
        ),
        division_field="order__division__code",
    ),
    "delivery_lines": Source(
        "delivery_lines",
        "Delivery note lines",
        ("sales", "stores"),
        "note__delivery_date",
        (
            Field("date", "Delivery date", "note__delivery_date", "date"),
            Field("number", "Delivery note", "note__number"),
            Field("order", "Sales order", "note__order__number"),
            Field("customer", "Customer", "note__order__customer__name"),
            Field("division", "Division", "note__order__division__code"),
            Field("status", "Status", "note__status"),
            Field("vehicle", "Vehicle no.", "note__vehicle_no"),
            Field("ship_to", "Delivered to (address)", "note__delivery_address"),
            Field("description", "Description", "order_line__description"),
            Field("item", "Item code", "item__code"),
            Field("quantity", "Quantity", "quantity", "number"),
        ),
        division_field="note__order__division__code",
    ),
    "customer_receipts": Source(
        "customer_receipts",
        "Customer receipts",
        "payments",
        "receipt_date",
        (
            Field("date", "Date", "receipt_date", "date"),
            Field("number", "Receipt", "number"),
            Field("customer", "Customer", "customer__name"),
            Field("division", "Division (first invoice)", "division_code"),
            Field("method", "Method", "method"),
            Field("reference", "Reference / cheque no.", "reference"),
            Field("cheque_date", "Cheque date", "cheque_date", "date"),
            Field("account", "Bank or cash account", "account__name"),
            Field("status", "Status", "status"),
            Field("currency", "Currency", "currency__code"),
            Field("amount", "Amount (currency)", "amount", "money"),
            Field("amount_lkr", "Amount (LKR)", "amount_lkr", "money"),
        ),
        division_field="division_code",
    ),
    "po_lines": Source(
        "po_lines",
        "Purchase order lines",
        "purchasing",
        "order__po_date",
        (
            Field("date", "PO date", "order__po_date", "date"),
            Field("delivery_date", "Delivery date", "order__delivery_date", "date"),
            Field("number", "Purchase order", "order__number"),
            Field("revision", "Revision", "order__revision", "number"),
            Field("supplier", "Supplier", "order__supplier__name"),
            Field("division", "Division", "order__division__code"),
            Field("status", "Status", "order__status"),
            Field("item_code", "Item code", "item__code"),
            Field("item", "Item", "item__name"),
            Field("unit", "Unit", "unit"),
            Field("quantity", "Quantity ordered", "quantity", "number"),
            Field("received", "Received", "received_quantity", "number"),
            Field("to_come", "Still to come", "to_come", "number"),
            Field("unit_price", "Unit price", "unit_price", "money"),
            Field("currency", "Currency", "order__currency__code"),
            Field("amount", "Line total (currency)", "total", "money"),
            Field("amount_lkr", "Line total (LKR)", "amount_lkr", "money"),
        ),
        division_field="order__division__code",
    ),
    "grn_lines": Source(
        "grn_lines",
        "Goods received (GRN lines)",
        "stores",
        "receipt__receipt_date",
        (
            Field("date", "Date", "receipt__receipt_date", "date"),
            Field("number", "GRN", "receipt__number"),
            Field("po", "Purchase order", "receipt__purchase_order__number"),
            Field("supplier", "Supplier", "receipt__supplier__name"),
            Field("division", "Division", "receipt__division__code"),
            Field("store", "Store", "receipt__store__code"),
            Field("status", "Status", "receipt__status"),
            Field("item_code", "Item code", "item__code"),
            Field("item", "Item", "item__name"),
            Field("received", "Received", "received_quantity", "number"),
            Field("damaged", "Damaged", "damaged_quantity", "number"),
            Field("excess", "Over the PO", "excess_quantity", "number"),
        ),
        division_field="receipt__division__code",
    ),
    "inspections": Source(
        "inspections",
        "Incoming inspections (QC)",
        "quality",
        "line__receipt__receipt_date",
        (
            Field("date", "GRN date", "line__receipt__receipt_date", "date"),
            Field("decided", "Decided on", "decided_at__date", "date"),
            Field("grn", "GRN", "line__receipt__number"),
            Field("supplier", "Supplier", "line__receipt__supplier__name"),
            Field("division", "Division", "line__receipt__division__code"),
            Field("item_code", "Item code", "line__item__code"),
            Field("item", "Item", "line__item__name"),
            Field("status", "Status", "status"),
            Field("decision", "Decision", "decision"),
            Field("inspector", "Inspector", "inspector__full_name"),
            Field("received", "Received", "line__received_quantity", "number"),
            Field("accepted", "Accepted", "accepted_quantity", "number"),
            Field("rejected", "Rejected", "rejected_quantity", "number"),
        ),
        division_field="line__receipt__division__code",
    ),
    "fixed_assets": Source(
        "fixed_assets",
        "Fixed assets (the register)",
        "accounting",
        "acquisition_date",
        (
            Field("date", "Acquired", "acquisition_date", "date"),
            Field("code", "Asset code", "code"),
            Field("name", "Asset", "name"),
            Field("asset_class", "Class", "asset_class__name"),
            Field("division", "Division", "division__code"),
            Field("machine", "Machine", "machine__code"),
            Field("status", "Status", "status"),
            Field("disposed_on", "Disposed on", "disposed_on", "date"),
            Field("cost", "Cost (LKR)", "cost", "money"),
            Field("accumulated", "Depreciation to date (LKR)", "accumulated", "money"),
            Field("book_value", "Book value (LKR)", "book_value", "money"),
        ),
    ),
}


def _invoice_lines(user: User) -> QuerySet:
    from apps.sales import invoices
    from apps.sales.models import TaxInvoiceLine

    return TaxInvoiceLine.objects.filter(
        invoice__in=invoices.visible(user).exclude(status="draft")
    ).annotate(amount_lkr=_lkr("amount", "invoice__exchange_rate"))


def _supplier_invoice_lines(user: User) -> QuerySet:
    from django.db.models import DecimalField, Value
    from django.db.models.functions import Coalesce

    from apps.purchasing import invoices
    from apps.purchasing.models import SupplierInvoiceLine

    # An LKR invoice keeps no rate.
    one = Value(Decimal("1"), output_field=DecimalField(max_digits=18, decimal_places=6))
    return (
        SupplierInvoiceLine.objects.filter(invoice__in=invoices.visible(user))
        .annotate(rate_lkr=Coalesce("invoice__exchange_rate", one))
        .annotate(amount_lkr=_lkr("amount", "rate_lkr"))
    )


# Group 2 and 3 of the QuickBooks lists (owner, 25 Dec 2026): sales by item and customer in
# detail, and purchases by item and supplier in detail.
LINE_SOURCES = {
    "invoice_lines": Source(
        "invoice_lines",
        "Customer invoice lines",
        "sales",
        "invoice__invoice_date",
        (
            Field("date", "Invoice date", "invoice__invoice_date", "date"),
            Field("number", "Invoice", "invoice__number"),
            Field("customer", "Customer", "invoice__customer__name"),
            Field("division", "Division", "invoice__division__code"),
            Field("status", "Status", "invoice__status"),
            Field(
                "salesperson",
                "Salesperson (quotation)",
                "invoice__order__quotation__created_by__full_name",
            ),
            Field("product_code", "Product code", "product_code"),
            Field("description", "Description", "description"),
            Field("unit", "Unit", "unit"),
            Field("quantity", "Quantity", "quantity", "number"),
            Field("rate", "Unit price", "rate", "money"),
            Field("currency", "Currency", "invoice__currency__code"),
            Field("amount", "Amount (currency)", "amount", "money"),
            Field("tax_code", "Tax code", "tax_code__code"),
            Field("tax", "Tax (currency)", "tax_amount", "money"),
            Field("amount_lkr", "Amount before tax (LKR)", "amount_lkr", "money"),
            Field("account", "Sales account", "account__name"),
        ),
        division_field="invoice__division__code",
    ),
    "supplier_invoice_lines": Source(
        "supplier_invoice_lines",
        "Supplier invoice lines",
        "vouchers",
        "invoice__invoice_date",
        (
            Field("date", "Invoice date", "invoice__invoice_date", "date"),
            Field("number", "Our number", "invoice__number"),
            Field("invoice_no", "Supplier's number", "invoice__invoice_no"),
            Field("supplier", "Supplier", "invoice__supplier__name"),
            Field("division", "Division", "invoice__division__code"),
            Field("status", "Status", "invoice__status"),
            Field("item", "Item code", "item__code"),
            Field("item_name", "Item", "item__name"),
            Field("quantity", "Quantity", "quantity", "number"),
            Field("unit_price", "Unit price", "unit_price", "money"),
            Field("currency", "Currency", "invoice__currency__code"),
            Field("amount", "Amount (currency)", "amount", "money"),
            Field("tax_code", "Tax code", "tax_code__code"),
            Field("tax", "Tax (currency)", "tax_amount", "money"),
            Field("amount_lkr", "Amount before tax (LKR)", "amount_lkr", "money"),
        ),
        division_field="invoice__division__code",
    ),
    "purchase_request_lines": Source(
        "purchase_request_lines",
        "Purchase request lines",
        "purchasing",
        "request__created_at__date",
        (
            Field("date", "Raised on", "request__created_at__date", "date"),
            Field("needed_by", "Needed by", "request__needed_by", "date"),
            Field("number", "Purchase request", "request__number"),
            Field("division", "Division", "request__division__code"),
            Field("status", "Status", "request__status"),
            Field("supplier", "Suggested supplier", "request__supplier__name"),
            Field("item_code", "Item code", "item__code"),
            Field("item", "Item", "item__name"),
            Field("unit", "Unit", "item__unit"),
            Field("quantity", "Quantity", "quantity", "number"),
            Field("from_reorder", "From reorder level", "request__from_reorder"),
            Field("purchase_order", "Purchase order", "request__purchase_order__number"),
            Field("raised_by", "Raised by", "request__created_by__username"),
        ),
        division_field="request__division__code",
    ),
    "production_orders": Source(
        "production_orders",
        "Production orders",
        ("production_planning", "shop_floor"),
        "created_at__date",
        (
            Field("date", "Created on", "created_at__date", "date"),
            Field("released", "Released on", "released_at__date", "date"),
            Field("completed", "Completed on", "completed_at__date", "date"),
            Field("number", "Production order", "number"),
            Field("division", "Division", "division__code"),
            Field("status", "Status", "status"),
            Field("purpose", "For", "purpose"),
            Field("item_code", "Item code", "item__code"),
            Field("item", "Item", "item__name"),
            Field("mould", "Mould", "mould__code"),
            Field("customer", "Customer", "sales_line__order__customer__name"),
            Field("sales_order", "Sales order", "sales_line__order__number"),
            Field("quantity", "Quantity", "quantity", "number"),
            Field("made", "Good pieces made", "made", "number"),
            Field("to_make", "Still to make", "to_make", "number"),
        ),
    ),
}
SOURCES.update(MORE_SOURCES)
SOURCES.update(LINE_SOURCES)

QUERIES = {
    "journal_lines": _journal_lines,
    "vouchers": _vouchers,
    "sales_invoices": _sales_invoices,
    "supplier_invoices": _supplier_invoices,
    "stock_movements": _stock,
    "payroll_lines": _payroll_lines,
    "moulding_runs": _moulding_runs,
    "downtime": _downtime,
    "job_cards": _job_cards,
    "order_costs": _order_costs,
    "closed_orders": _closed_orders,
    "quotations": _quotations,
    "sales_order_lines": _sales_order_lines,
    "delivery_lines": _delivery_lines,
    "customer_receipts": _customer_receipts,
    "po_lines": _po_lines,
    "grn_lines": _grn_lines,
    "inspections": _inspections,
    "fixed_assets": _fixed_assets,
    "invoice_lines": _invoice_lines,
    "supplier_invoice_lines": _supplier_invoice_lines,
    "purchase_request_lines": _purchase_request_lines,
    "production_orders": _production_orders,
}

# Ready-made reports to start from.
PRESETS = [
    {
        "name": "Sales by customer, by month",
        "definition": {
            "source": "sales_invoices",
            "columns": ["customer", "amount_lkr"],
            "group_by": "customer",
            "period": "month",
            "measure": "amount_lkr",
        },
    },
    {
        "name": "Costs by account and division",
        "definition": {
            "source": "journal_lines",
            "columns": ["account", "debit", "credit"],
            "filters": [{"field": "account_type", "op": "equals", "value": "expense"}],
            "group_by": "account",
            "period": "division",
            "measure": "debit",
        },
    },
    {
        "name": "Vouchers by payee",
        "definition": {
            "source": "vouchers",
            "columns": ["date", "number", "payee", "type", "status", "amount"],
            "group_by": "payee",
            "sort": [{"field": "date", "desc": False}],
        },
    },
    {
        "name": "Purchases by supplier, by month",
        "definition": {
            "source": "supplier_invoices",
            "columns": ["supplier", "amount_lkr"],
            "group_by": "supplier",
            "period": "month",
            "measure": "amount_lkr",
        },
    },
    {
        "name": "Stock movement value by item",
        "definition": {
            "source": "stock_movements",
            "columns": ["date", "item_code", "item", "kind", "quantity", "value"],
            "group_by": "item",
        },
    },
    {
        "name": "Payroll cost by division, by month",
        "definition": {
            "source": "payroll_lines",
            "columns": ["division", "gross"],
            "group_by": "division",
            "period": "month",
            "measure": "gross",
        },
    },
    {
        "name": "Good pieces by machine, by month",
        "definition": {
            "source": "moulding_runs",
            "columns": ["machine", "good"],
            "group_by": "machine",
            "period": "month",
            "measure": "good",
        },
    },
    {
        "name": "Downtime hours by reason",
        "definition": {
            "source": "downtime",
            "columns": ["date", "machine", "reason", "hours"],
            "group_by": "reason",
        },
    },
    {
        "name": "Margin of closed orders by customer",
        "definition": {
            "source": "closed_orders",
            "columns": ["customer", "order", "revenue", "cost", "margin"],
            "group_by": "customer",
        },
    },
    # Report builder part 2 (owner, 25 Dec 2026).
    {
        "name": "Stock on hand by item and store, today",
        "definition": {
            "source": "stock_movements",
            "columns": ["item_code", "item", "store", "quantity", "value"],
            "filters": [{"field": "date", "op": "upto", "value": "today"}],
            "summary": True,
        },
    },
    {
        "name": "Sales orders still to deliver, by customer",
        "definition": {
            "source": "sales_order_lines",
            "columns": [
                "order",
                "date",
                "description",
                "quantity",
                "delivered",
                "to_deliver",
                "amount_lkr",
            ],
            "filters": [
                {"field": "to_deliver", "op": "from", "value": "0.001"},
                {"field": "status", "op": "not", "value": "cancelled"},
                {"field": "status", "op": "not", "value": "draft"},
            ],
            "group_by": "customer",
        },
    },
    {
        "name": "Purchase orders still to come, by supplier",
        "definition": {
            "source": "po_lines",
            "columns": ["number", "delivery_date", "item", "quantity", "received", "to_come"],
            "filters": [
                {"field": "to_come", "op": "from", "value": "0.001"},
                {"field": "status", "op": "not", "value": "cancelled"},
                {"field": "status", "op": "not", "value": "closed"},
                {"field": "status", "op": "not", "value": "revised"},
                {"field": "status", "op": "not", "value": "draft"},
            ],
            "group_by": "supplier",
        },
    },
    {
        "name": "Quotations last month, by salesperson",
        "definition": {
            "source": "quotations",
            "columns": ["number", "date", "customer", "status", "amount_lkr"],
            "filters": [
                {"field": "date", "op": "in", "value": "last_month"},
                {"field": "status", "op": "not", "value": "revised"},
            ],
            "group_by": "salesperson",
        },
    },
    {
        "name": "Money received this month, by customer",
        "definition": {
            "source": "customer_receipts",
            "columns": ["customer", "amount_lkr"],
            "filters": [
                {"field": "date", "op": "in", "value": "this_month"},
                {"field": "status", "op": "not", "value": "rejected"},
            ],
            "summary": True,
        },
    },
    {
        "name": "Fixed asset register by class",
        "definition": {
            "source": "fixed_assets",
            "columns": ["code", "name", "division", "cost", "accumulated", "book_value"],
            "filters": [{"field": "status", "op": "equals", "value": "active"}],
            "group_by": "asset_class",
        },
    },
    # From SAP's list (owner, 25 Dec 2026): purchase orders by item and by supplier (ME2M,
    # ME2L), purchase requests still open (ME5A), production orders (COOIS).
    {
        "name": "Purchase orders this year, by item",
        "definition": {
            "source": "po_lines",
            "columns": ["number", "date", "supplier", "quantity", "received", "amount_lkr"],
            "filters": [
                {"field": "date", "op": "in", "value": "this_year"},
                {"field": "status", "op": "not", "value": "cancelled"},
                {"field": "status", "op": "not", "value": "revised"},
            ],
            "group_by": "item",
        },
    },
    {
        "name": "Purchase orders this year, by supplier",
        "definition": {
            "source": "po_lines",
            "columns": ["number", "date", "item", "quantity", "received", "amount_lkr"],
            "filters": [
                {"field": "date", "op": "in", "value": "this_year"},
                {"field": "status", "op": "not", "value": "cancelled"},
                {"field": "status", "op": "not", "value": "revised"},
            ],
            "group_by": "supplier",
        },
    },
    {
        "name": "Purchase requests not yet ordered",
        "definition": {
            "source": "purchase_request_lines",
            "columns": ["number", "date", "needed_by", "item", "quantity", "status"],
            "filters": [
                {"field": "status", "op": "not", "value": "ordered"},
                {"field": "status", "op": "not", "value": "cancelled"},
                {"field": "status", "op": "not", "value": "rejected"},
            ],
            "group_by": "division",
        },
    },
    {
        "name": "Production orders still to make",
        "definition": {
            "source": "production_orders",
            "columns": ["number", "released", "item", "customer", "quantity", "made", "to_make"],
            "filters": [{"field": "status", "op": "equals", "value": "released"}],
            "group_by": "division",
        },
    },
]

OPS = {
    "text": {"equals": "iexact", "contains": "icontains", "not": "iexact"},
    # "in" and "upto" take a moving period (RELATIVE), worked out on the day the report runs.
    "date": {"from": "gte", "to": "lte", "equals": "exact", "in": "range", "upto": "lte"},
    "money": {"from": "gte", "to": "lte", "equals": "exact"},
    "number": {"from": "gte", "to": "lte", "equals": "exact"},
}


# Moving periods for date filters, so a saved or emailed report needs no new dates. Weeks
# start on Monday; quarters and years are the company's financial ones (from April).
RELATIVE = {
    "today": "Today",
    "yesterday": "Yesterday",
    "this_week": "This week",
    "last_week": "Last week",
    "last_7_days": "The last 7 days",
    "last_30_days": "The last 30 days",
    "this_month": "This month",
    "last_month": "Last month",
    "this_quarter": "This quarter",
    "last_quarter": "Last quarter",
    "this_year": "This financial year",
    "last_year": "Last financial year",
}


def _month_start(day: date, back: int = 0) -> date:
    index = day.year * 12 + day.month - 1 - back
    return date(index // 12, index % 12 + 1, 1)


def period_range(key: str, today: date | None = None) -> tuple[date, date]:
    """The first and last day of a moving period, on `today`."""
    from datetime import timedelta

    from .budgets import year_start_of

    today = today or date.today()
    day = timedelta(days=1)
    if key == "today":
        return today, today
    if key == "yesterday":
        return today - day, today - day
    if key in ("this_week", "last_week"):
        start = today - timedelta(days=today.weekday())
        if key == "last_week":
            start -= timedelta(days=7)
        return start, start + timedelta(days=6)
    if key == "last_7_days":
        return today - timedelta(days=6), today
    if key == "last_30_days":
        return today - timedelta(days=29), today
    if key in ("this_month", "last_month"):
        start = _month_start(today, 1 if key == "last_month" else 0)
        return start, _month_start(start, -1) - day
    year = year_start_of(today)
    if key in ("this_quarter", "last_quarter"):
        months = (today.year - year.year) * 12 + today.month - year.month
        start = _month_start(year, -(months // 3) * 3)
        if key == "last_quarter":
            start = _month_start(start, 3)
        return start, _month_start(start, -3) - day
    if key in ("this_year", "last_year"):
        start = year if key == "this_year" else _month_start(year, 12)
        return start, _month_start(start, -12) - day
    raise ReportError(f"{key!r} is not a period.")


def describe_filters(d: "Definition", today: date | None = None) -> str:
    """The filters in words, for a report's heading and its email: moving periods with
    the dates they stood for on the day."""
    parts = []
    for field, op, value in d.filters:
        if op in ("in", "upto"):
            start, end = period_range(value, today)
            if op == "in":
                parts.append(f"{field.label}: {RELATIVE[value].lower()} ({start} to {end})")
            else:
                parts.append(f"{field.label}: up to the end of {RELATIVE[value].lower()} ({end})")
        else:
            words = {"from": "from", "to": "to", "equals": "is", "contains": "contains"}
            words = words | {"not": "is not"}
            words = words[op]
            parts.append(f"{field.label} {words} {value}")
    return "; ".join(parts)


def _areas(source: Source) -> tuple:
    return (source.area,) if isinstance(source.area, str) else tuple(source.area)


def sources_for(user: User) -> list[Source]:
    access = effective_access(user)
    return [
        s
        for s in SOURCES.values()
        if any(access.has(a, "view") for a in _areas(s)) and (s.allowed is None or s.allowed(user))
    ]


# --- Checking a definition -------------------------------------------------------------------


@dataclass
class Definition:
    source: Source
    columns: list[Field]
    filters: list[tuple[Field, str, object]]
    group_by: Field | None
    sort: list[tuple[Field, bool]]
    period: str
    measure: Field | None
    # One line per group with its totals, worked out by the database (no row limit on what is
    # added up): e.g. stock movements up to a date, one line per item = stock on hand.
    summary: bool = False


def _value(field: Field, value, op: str = ""):
    text = str(value if value is not None else "").strip()
    if not text:
        raise ReportError(f"Give a value for the filter on {field.label}.")
    if op in ("in", "upto"):
        if text not in RELATIVE:
            raise ReportError(f"{field.label}: choose a period such as last month.")
        return text
    if field.kind == "date":
        try:
            return date.fromisoformat(text)
        except ValueError:
            raise ReportError(f"{field.label}: give a date like 2026-10-31.") from None
    if field.kind in ("money", "number"):
        try:
            number = Decimal(text.replace(",", ""))
        except InvalidOperation:
            raise ReportError(f"{field.label}: {text!r} is not a number.") from None
        if not number.is_finite():
            raise ReportError(f"{field.label}: {text!r} is not a number.")
        return number
    return text[:200]


def parse(user: User, raw) -> Definition:
    """Check a definition (a dict, or its JSON) against what the user may see."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            raise ReportError("The report could not be read.") from None
    if not isinstance(raw, dict):
        raise ReportError("The report could not be read.")
    source = SOURCES.get(str(raw.get("source", "")))
    if source is None:
        raise ReportError("Choose a data source.")
    if source not in sources_for(user):
        raise ReportError(f"You do not have access to {source.label.lower()}.")
    columns = [source.field(str(k)) for k in (raw.get("columns") or [])][:20]
    if not columns:
        raise ReportError("Choose at least one column.")
    filters = []
    for f in (raw.get("filters") or [])[:20]:
        if not isinstance(f, dict):
            raise ReportError("A filter could not be read.")
        field = source.field(str(f.get("field", "")))
        op = str(f.get("op", ""))
        if op not in OPS[field.kind]:
            raise ReportError(f"{field.label} cannot be filtered with {op!r}.")
        filters.append((field, op, _value(field, f.get("value"), op)))
    group_by = source.field(str(raw["group_by"])) if raw.get("group_by") else None
    if group_by is not None and group_by.kind in ("money", "number"):
        raise ReportError("Group by a name, a code or a date, not an amount.")
    sort = []
    for s in (raw.get("sort") or [])[:3]:
        if isinstance(s, dict) and s.get("field"):
            sort.append((source.field(str(s["field"])), bool(s.get("desc"))))
    period = str(raw.get("period") or "")
    if period not in ("", "month", "division"):
        raise ReportError("Period columns are by month or by division.")
    measure = None
    if period:
        measure = source.field(str(raw.get("measure") or ""))
        if measure.kind not in ("money", "number"):
            raise ReportError("Choose an amount to spread over the period columns.")
    summary = bool(raw.get("summary"))
    if summary and period:
        raise ReportError("Totals only and period columns cannot be used together.")
    if summary and not any(c.kind in ("money", "number") for c in columns):
        raise ReportError("Totals only needs at least one amount or quantity column.")
    return Definition(source, columns, filters, group_by, sort, period, measure, summary)


# --- Running ---------------------------------------------------------------------------------


def _rows(user: User, d: Definition, today: date | None = None) -> QuerySet:
    rows = QUERIES[d.source.key](user)
    for field, op, value in d.filters:
        if op in ("in", "upto"):
            start, end = period_range(value, today)
            rows = rows.filter(**{f"{field.path}__lte": end})
            if op == "in":
                rows = rows.filter(**{f"{field.path}__gte": start})
            continue
        lookup = {f"{field.path}__{OPS[field.kind][op]}": value}
        rows = rows.exclude(**lookup) if op == "not" else rows.filter(**lookup)
    return rows


def _cell(field: Field, value):
    if value is None:
        return ""
    if field.kind == "money":
        return f"{Decimal(value):.2f}"
    if field.kind == "number":
        return f"{Decimal(value).normalize():f}"
    return value


def _sums(fields: list[Field], rows: list[dict]) -> dict:
    out = {}
    for f in fields:
        if f.kind in ("money", "number"):
            total = sum((Decimal(r[f.key] or 0) for r in rows), ZERO)
            out[f.key] = _cell(f, total)
    return out


def run(user: User, d: Definition, today: date | None = None) -> dict:
    if d.period:
        return _pivot(user, d, today)
    if d.summary:
        return _summary(user, d, today)
    fields = list(d.columns)
    if d.group_by and d.group_by not in fields:
        fields.insert(0, d.group_by)
    order = [("-" if desc else "") + f.path for f, desc in d.sort]
    if d.group_by:
        order.insert(0, d.group_by.path)
    rows = _rows(user, d, today).order_by(*(order or ["pk"]))
    found = list(rows.values(*[f.path for f in fields])[: MAX_ROWS + 1])
    truncated = len(found) > MAX_ROWS
    found = [{f.key: r[f.path] for f in fields} for r in found[:MAX_ROWS]]
    return _layout(d, fields, found, truncated)


def _summary(user: User, d: Definition, today: date | None = None) -> dict:
    """One line per combination of the name, code and date columns, its amounts and
    quantities added up by the database."""
    fields = list(d.columns)
    if d.group_by and d.group_by not in fields:
        fields.insert(0, d.group_by)
    keys = [f for f in fields if f.kind not in ("money", "number")]
    sums = {f.key: f"sum_{i}" for i, f in enumerate(fields) if f.kind in ("money", "number")}
    order = [d.group_by.path] if d.group_by else []
    for f, desc in d.sort:
        order.append(("-" if desc else "") + (sums[f.key] if f.key in sums else f.path))
    order += [k.path for k in keys]
    rows = (
        _rows(user, d, today)
        .order_by()
        .values(*[k.path for k in keys])
        .annotate(**{alias: Sum(f.path) for f in fields if (alias := sums.get(f.key))})
        .order_by(*order)
    )
    found = list(rows[: MAX_ROWS + 1])
    truncated = len(found) > MAX_ROWS
    found = [
        {f.key: r[sums[f.key]] if f.key in sums else r[f.path] for f in fields}
        for r in found[:MAX_ROWS]
    ]
    return _layout(d, fields, found, truncated)


def _layout(d: Definition, fields: list[Field], found: list[dict], truncated: bool) -> dict:
    # Subtotal and total labels go in the first text column (a date column holds dates only).
    label = next((f.key for f in fields if f.kind == "text"), None)

    def labelled(text: str) -> dict:
        return {label: text} if label else {}

    out = []
    if d.group_by:
        groups: OrderedDict = OrderedDict()
        for r in found:
            groups.setdefault(r[d.group_by.key], []).append(r)
        for key, members in groups.items():
            for r in members:
                out.append({"kind": "line", "cells": {f.key: _cell(f, r[f.key]) for f in fields}})
            out.append(
                {
                    "kind": "subtotal",
                    "cells": labelled(f"{_cell(d.group_by, key) or '(none)'}: total")
                    | _sums(fields, members),
                }
            )
    else:
        out = [
            {"kind": "line", "cells": {f.key: _cell(f, r[f.key]) for f in fields}} for r in found
        ]
    if any(f.kind in ("money", "number") for f in fields):
        out.append({"kind": "total", "cells": labelled("Total") | _sums(fields, found)})
    return {
        "columns": [{"key": f.key, "label": f.label, "kind": f.kind} for f in fields],
        "rows": out,
        "count": len(found),
        "truncated": truncated,
    }


def _pivot(user: User, d: Definition, today: date | None = None) -> dict:
    rows = _rows(user, d, today)
    if d.period == "month":
        bucket = TruncMonth(d.source.date_field)
    else:
        bucket = F(d.source.division_field)
    group = d.group_by.path if d.group_by else None
    values = [group] if group else []
    found = (
        rows.annotate(bucket=bucket)
        .values(*values, "bucket")
        .annotate(total=Sum(d.measure.path))
        .order_by(*values, "bucket")
    )
    buckets: list = []
    table: OrderedDict = OrderedDict()
    for r in found:
        b = r["bucket"]
        b = b.strftime("%Y-%m") if hasattr(b, "strftime") else (b or "(none)")
        if b not in buckets:
            buckets.append(b)
        key = r[group] if group else "Total"
        table.setdefault(key, {})[b] = table.get(key, {}).get(b, ZERO) + (r["total"] or ZERO)
    buckets.sort()
    label_key = d.group_by.key if d.group_by else "row"
    columns = [{"key": label_key, "label": d.group_by.label if d.group_by else "", "kind": "text"}]
    columns += [{"key": b, "label": b, "kind": d.measure.kind} for b in buckets]
    columns.append({"key": "total", "label": "Total", "kind": d.measure.kind})
    out = []
    grand = {b: ZERO for b in buckets}
    for key, cells in table.items():
        line = {label_key: _cell(d.group_by, key) if d.group_by else key}
        for b in buckets:
            line[b] = _cell(d.measure, cells.get(b, ZERO))
            grand[b] += cells.get(b, ZERO)
        line["total"] = _cell(d.measure, sum(cells.values(), ZERO))
        out.append({"kind": "line", "cells": line})
    total = {label_key: "Total"} | {b: _cell(d.measure, grand[b]) for b in buckets}
    total["total"] = _cell(d.measure, sum(grand.values(), ZERO))
    out.append({"kind": "total", "cells": total})
    return {"columns": columns, "rows": out, "count": len(table), "truncated": False}


def flat(result: dict) -> tuple[list, list[dict]]:
    """A result as export columns and rows (subtotals and totals in bold)."""
    from apps.core.exports import STRONG, Column

    columns = [
        Column(
            c["key"], c["label"], c["kind"] if c["kind"] in ("money", "date", "number") else "text"
        )
        for c in result["columns"]
    ]
    rows = [r["cells"] | ({STRONG: True} if r["kind"] != "line" else {}) for r in result["rows"]]
    return columns, rows


def title_of(d: Definition, name: str = "") -> str:
    return name or d.source.label


# --- Saved reports ---------------------------------------------------------------------------


def saved_for(user: User):
    """The reports the user saved, and those shared with a role they hold."""
    from django.db.models import Q

    from apps.core.models import UserRole

    from .models import SavedReport

    roles = UserRole.objects.filter(user=user).values_list("role_id", flat=True)
    return (
        SavedReport.objects.filter(Q(owner=user) | Q(shared_role_id__in=list(roles)))
        .select_related("owner", "shared_role", "schedule")
        .order_by("name")
    )


def save(user: User, *, name: str, raw, shared_role=None, report=None):
    from django.utils import timezone

    from apps.core.audit import audit_context

    from .models import SavedReport

    name = " ".join((name or "").split())
    if not name:
        raise ReportError("Give the report a name.")
    d = parse(user, raw)
    definition = raw if isinstance(raw, dict) else json.loads(raw)
    definition = {**definition, "source": d.source.key}
    if report is not None and report.owner_id != user.pk:
        raise ReportError("Only the person who saved a report changes it.")
    with audit_context("report_saved"):
        if report is None:
            return SavedReport.objects.create(
                name=name[:100], definition=definition, owner=user, shared_role=shared_role
            )
        report.name = name[:100]
        report.definition = definition
        report.shared_role = shared_role
        report.updated_at = timezone.now()
        report.save()
        return report


def delete(user: User, report) -> None:
    from apps.core.audit import audit_context

    if report.owner_id != user.pk:
        raise ReportError("Only the person who saved a report deletes it.")
    with audit_context("report_deleted"):
        report.delete()
