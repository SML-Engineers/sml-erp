"""Past sales invoices (catch-up, owner 26 Dec 2026; backlog P2-30).

Tax invoices already issued from QuickBooks between 1 April 2026 and go-live are typed in
again, with their QuickBooks number and date, so the ERP holds the whole year. They are quick
to type: customer, number, date and the lines as printed.

- Only inside the open catch-up period (apps/accounting/catchup.py).
- Saved as a draft (changed or deleted freely), then recorded by someone who may issue tax
  invoices. Recording:
  - refuses a number used before, by any invoice or given by the ERP's own numbering; the
    number is then kept so that the ERP never gives it (rule 10: the number series is never
    bypassed for new invoices);
  - checks the number's form against the tax invoice format of its division and month
    (YYMMM_IC_XX); one that differs must be confirmed ("Yes, this is the number printed");
  - works out the taxes at the rates in force on the invoice date (rule 11) and refuses the
    invoice unless the total agrees with the total printed on the QuickBooks invoice, so a
    typing mistake is caught at once;
  - posts Dr Accounts receivable (the customer), Cr the division's sales (or tooling)
    account and each tax's account, dated the invoice date (closed months refused).
- No sales order, delivery note or stock, no credit check, and the invoice is never printed
  or emailed (the customer has QuickBooks' copy). It is paid by receipts and corrected by
  credit notes like any other invoice.
- The numbers recorded for each division and month are listed with any missing running
  numbers, for the Accountant to find the invoices not typed yet.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.accounting import catchup, journal
from apps.accounting.models import TaxCode
from apps.accounting.services import AccountingError
from apps.core.access import division_scope
from apps.core.audit import audit_context
from apps.core.models import Company, Division, User
from apps.core.numbering import (
    LITERAL,
    NumberSeriesError,
    example,
    pattern,
    reserve,
    was_given,
)
from apps.masters import currencies, customers
from apps.masters.models import Customer

from . import invoices, words
from .invoices import DOC, _accounts, _compute, _journal_lines, invoice_rate
from .models import TaxInvoice, TaxInvoiceLine
from .services import SalesError

St = TaxInvoice.Status
MAX_LINES = 60


@dataclass
class LineInput:
    description: str
    quantity: object
    rate: object
    tax_code: TaxCode | None = None
    discount: object = "0"
    unit: str = "pcs"
    product_code: str = ""
    tooling: bool = False


@dataclass
class Values:
    division: Division
    customer: Customer
    number: str
    invoice_date: date | None
    printed_total: object
    lines: list[LineInput] = field(default_factory=list)
    supply_date: date | None = None
    customer_po: str = ""
    notes: str = ""


def visible(user: User) -> QuerySet[TaxInvoice]:
    if not invoices.can_view(user):
        return TaxInvoice.objects.none()
    return TaxInvoice.objects.filter(catch_up=True, division__in=division_scope(user))


def _decimal(value, where: str, places: int) -> Decimal:
    if isinstance(value, float):
        raise SalesError(f"{where}: amounts must be exact decimals.")
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise SalesError(f"{where}: {value!r} is not a number.") from None
    if not number.is_finite():
        raise SalesError(f"{where}: {value!r} is not a number.")
    return number.quantize(Decimal(1).scaleb(-places))


def _clean_number(text: str) -> str:
    text = (text or "").strip().upper()
    if not text:
        raise SalesError("Type the invoice number as printed on the QuickBooks invoice.")
    if len(text) > 40 or not LITERAL.match(text):
        raise SalesError(
            f"“{text}” cannot be a tax invoice number: at most 40 letters, digits and - / . _"
        )
    return text


def _number_taken(number: str, exclude: int | None = None) -> str:
    rows = TaxInvoice.objects.filter(number=number) | TaxInvoice.objects.filter(
        catch_up=True, catch_up_number=number
    )
    if exclude:
        rows = rows.exclude(pk=exclude)
    if rows.exists():
        return f"Tax invoice number {number} is in the ERP already."
    if was_given(DOC, number):
        return f"Tax invoice number {number} has been given by the ERP already."
    return ""


def form_differs(number: str, division: Division, on_date: date) -> str:
    """Why the number does not look like the division's tax invoice numbers of that month
    ("" when it does)."""
    try:
        if pattern(DOC, division=division, on_date=on_date).match(number):
            return ""
        sample, _ = example(DOC, division=division, on_date=on_date)
    except NumberSeriesError as error:
        return str(error)
    return (
        f"{number} does not look like a tax invoice number of division {division.code} for "
        f"{on_date:%B %Y} (for example {sample})."
    )


def _lines(invoice: TaxInvoice, lines: list[LineInput]) -> None:
    if not lines:
        raise SalesError("Add at least one line, as printed on the invoice.")
    if len(lines) > MAX_LINES:
        raise SalesError(f"At most {MAX_LINES} lines.")
    try:
        accounts = _accounts(invoice.division)
    except SalesError:
        raise
    invoice.lines.all().delete()
    for n, given in enumerate(lines, start=1):
        where = f"Line {n}"
        text = " ".join((given.description or "").split())
        if not text:
            raise SalesError(f"{where}: the description is required.")
        quantity = _decimal(given.quantity, f"{where}, quantity", 3)
        rate = _decimal(given.rate, f"{where}, rate", 2)
        discount = _decimal(given.discount or "0", f"{where}, discount", 2)
        if quantity <= 0:
            raise SalesError(f"{where}: the quantity must be more than zero.")
        if rate < 0 or discount < 0:
            raise SalesError(f"{where}: the rate and the discount cannot be negative.")
        amount = (quantity * rate).quantize(Decimal("0.01"))
        if discount > amount:
            raise SalesError(f"{where}: the discount is more than the amount.")
        account = accounts.tooling_account if given.tooling else accounts.account
        if account is None:
            raise SalesError(
                f"{where}: division {invoice.division.code} has no tooling account: the "
                "Accountant sets it on Accounts -> Sales accounts."
            )
        TaxInvoiceLine.objects.create(
            invoice=invoice,
            line_no=n,
            delivery_line=None,
            product_code=(given.product_code or "").strip()[:50],
            description=text[:2000],
            unit=((given.unit or "").strip() or "pcs")[:20],
            quantity=quantity,
            rate=rate,
            amount=amount,
            discount=discount,
            tax_code=given.tax_code,
            account=account,
        )


def save(user: User, invoice: TaxInvoice | None, values: Values) -> TaxInvoice:
    """Make or change a draft past invoice; the taxes and total are worked out to show."""
    if not invoices.can_prepare(user):
        raise SalesError("Entering past invoices needs Sales or Accounting: Enter.")
    if not division_scope(user).filter(pk=values.division.pk).exists():
        raise SalesError(f"You do not work in division {values.division.code}.")
    if not values.division.is_active:
        raise SalesError(f"Division {values.division.code} is deactivated.")
    try:
        catchup.require(values.invoice_date, "The invoice date")
        if values.supply_date:
            catchup.require(values.supply_date, "The date of supply")
    except AccountingError as error:
        raise SalesError(str(error)) from None
    number = _clean_number(values.number)
    printed = _decimal(values.printed_total, "The total printed on the invoice", 2)
    if printed <= 0:
        raise SalesError("The total printed on the invoice must be more than zero.")
    with audit_context("past_invoice_saved"), transaction.atomic():
        if invoice is None:
            invoice = TaxInvoice(catch_up=True, created_by=user, status=St.DRAFT)
        else:
            invoice = TaxInvoice.objects.select_for_update().get(pk=invoice.pk)
            if not invoice.catch_up or invoice.status != St.DRAFT:
                raise SalesError("Only a draft past invoice can be changed.")
        taken = _number_taken(number, exclude=invoice.pk)
        if taken:
            raise SalesError(taken)
        customer = values.customer
        invoice.division = values.division
        invoice.customer = customer
        invoice.customer_name = customer.name
        invoice.currency = customer.currency
        invoice.catch_up_number = number
        invoice.invoice_date = values.invoice_date
        invoice.supply_date = values.supply_date or values.invoice_date
        invoice.due_date = values.invoice_date + timedelta(days=customer.payment_terms_days)
        invoice.customer_po = (values.customer_po or "").strip()[:50]
        invoice.notes = (values.notes or "").strip()[:2000]
        invoice.printed_total = printed
        invoice.updated_at = timezone.now()
        invoice.save()
        _lines(invoice, values.lines)
        _compute(invoice)
        invoice.save()
        return invoice


def delete(user: User, invoice: TaxInvoice) -> None:
    if not invoices.can_prepare(user):
        raise SalesError("Deleting past invoices needs Sales or Accounting: Enter.")
    with audit_context("past_invoice_draft_deleted"), transaction.atomic():
        invoice = TaxInvoice.objects.select_for_update().get(pk=invoice.pk)
        if not invoice.catch_up or invoice.status != St.DRAFT:
            raise SalesError("Only a draft past invoice can be deleted.")
        invoice.delete()


def record(user: User, invoice: TaxInvoice, *, form_confirmed: bool = False) -> TaxInvoice:
    """Record the draft as issued, with its QuickBooks number, and post it."""
    if not invoices.can_issue_any(user):
        raise SalesError(
            "Recording past invoices needs the right to issue tax invoices: the Director, "
            "the Accountant, or a salesperson the Admin has given it to."
        )
    with audit_context("past_invoice_recorded"), transaction.atomic():
        invoice = (
            TaxInvoice.objects.select_for_update()
            .select_related("division", "customer", "currency")
            .get(pk=invoice.pk)
        )
        if not invoice.catch_up or invoice.status != St.DRAFT:
            raise SalesError("Only a draft past invoice can be recorded.")
        if not division_scope(user).filter(pk=invoice.division_id).exists():
            raise SalesError(f"You do not work in division {invoice.division.code}.")
        try:
            catchup.require(invoice.invoice_date, "The invoice date")
        except AccountingError as error:
            raise SalesError(str(error)) from None
        number = invoice.catch_up_number
        taken = _number_taken(number, exclude=invoice.pk)
        if taken:
            raise SalesError(taken)
        differs = form_differs(number, invoice.division, invoice.invoice_date)
        if differs and not form_confirmed:
            raise SalesError(
                f"{differs} Check it against the printed invoice and tick “Yes, this is the "
                "number printed” to record it."
            )
        company = Company.objects.filter(pk=1).first()
        if company is None or not company.tin:
            raise SalesError("The company's TIN is required on a tax invoice: Settings -> Company.")
        _compute(invoice)
        if invoice.total_amount <= 0:
            raise SalesError("The invoice total must be more than zero.")
        if invoice.total_amount != invoice.printed_total:
            raise SalesError(
                f"The lines and taxes add up to {invoice.total_amount:,.2f}, but the total "
                f"printed on the invoice is {invoice.printed_total:,.2f}. Check the quantities, "
                "rates, discounts and tax codes."
            )
        customer = invoice.customer
        invoice.supplier_name = company.name
        invoice.supplier_tin = company.tin
        invoice.supplier_address = company.address
        invoice.supplier_phone = company.phone
        invoice.supplier_email = company.email
        invoice.customer_name = customer.name
        invoice.customer_tin = customer.tin
        invoice.customer_address = customer.billing_address
        invoice.number = number
        invoice.amount_in_words = words.amount(invoice.total_amount, invoice.currency.code)
        try:
            reserve(DOC, number, division=invoice.division)
            entry = journal.post(
                user,
                entry_date=invoice.invoice_date,
                narration=f"Tax invoice {number} to {customer.name} (issued in QuickBooks)"
                + (f" (PO {invoice.customer_po})" if invoice.customer_po else ""),
                lines=_journal_lines(invoice),
                source_type=DOC,
                source_id=number,
            )
        except (AccountingError, NumberSeriesError) as error:
            raise SalesError(str(error)) from None
        currencies.mark_rate_used(invoice_rate(invoice))
        invoice.journal_entry = entry
        invoice.status = St.ISSUED
        invoice.issued_by = user
        invoice.issued_at = timezone.now()
        invoice.updated_at = invoice.issued_at
        invoice.save()
        customers.mark_used(customer)
        return invoice


def numbering(user: User) -> list[dict]:
    """For each division and month: the past invoices recorded, the first and last number,
    the running numbers missing between 1 and the last, and the numbers of another form."""
    groups: dict[tuple, dict] = {}
    rows = (
        visible(user)
        .filter(status=St.ISSUED)
        .select_related("division")
        .order_by("invoice_date", "number")
    )
    for inv in rows:
        month = inv.invoice_date.replace(day=1)
        key = (inv.division_id, month)
        group = groups.setdefault(
            key,
            {
                "division": inv.division.code,
                "month": month.strftime("%Y-%m"),
                "count": 0,
                "total": Decimal("0"),
                "runs": set(),
                "other": [],
                "example": inv,
            },
        )
        group["count"] += 1
        group["total"] += inv.total_lkr
        try:
            found = pattern(DOC, division=inv.division, on_date=inv.invoice_date).match(inv.number)
        except NumberSeriesError:
            found = None
        if found:
            group["runs"].add(int(found.group("run")))
        else:
            group["other"].append(inv.number)
    out = []
    for group in groups.values():
        runs = group.pop("runs")
        first = group.pop("example")
        _, width = example(DOC, division=first.division, on_date=first.invoice_date)
        missing = sorted(set(range(1, max(runs) + 1)) - runs) if runs else []
        group |= {
            "total": f"{group['total']:.2f}",
            "first": min(runs) if runs else None,
            "last": max(runs) if runs else None,
            "missing": [str(n).zfill(width) for n in missing[:200]],
            "missing_count": len(missing),
        }
        out.append(group)
    out.sort(key=lambda g: (g["month"], g["division"]))
    return out
