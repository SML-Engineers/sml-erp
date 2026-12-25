"""The printed credit note (P2-06): the supplier's and customer's TIN, name and address as on
the original tax invoice, the credit note's number and date, the invoice it corrects (number
and date) and why; the lines credited (product code, description, quantity returned, amount);
the taxes on them as on the invoice (SSCL, subtotal, VAT; no SSCL row for a customer with
SSCL inside its prices) and the total credited, in figures
and words; signature lines. Dates MM/DD/YYYY, as on the tax invoice. A note not yet approved
carries a large DRAFT mark and no number."""

from decimal import Decimal

from apps.accounting import taxes

from . import pricing
from .document_pdf import money
from .models import CreditNote


def _day(value) -> str:
    return f"{value:%m/%d/%Y}" if value else ""


DRAFT_MARK = "DRAFT – NOT APPROVED"


def printed_lines(note: CreditNote) -> list[tuple]:
    """Each credited line as printed: (line, amount). When the invoice had SSCL inside the
    customer's prices (owner, 25 Dec 2026), the amount includes the line's SSCL, as on the
    invoice; the books still credit SSCL on its own."""
    lines = list(note.lines.select_related("invoice_line__tax_code"))
    if not note.invoice.sscl_in_price:
        return [(line, line.amount) for line in lines]
    out = []
    for line in lines:
        code = line.invoice_line.tax_code
        sscl = Decimal("0")
        if code is not None:
            result = taxes.calculate(code, line.amount, note.invoice.invoice_date)
            sscl = sum(
                (p.amount for p in result.lines if pricing.goes_inside(p.component)),
                Decimal("0"),
            )
        out.append((line, line.amount + sscl))
    return out


def total_rows(note: CreditNote) -> list[tuple]:
    """The rows under the lines: (label, amount, strong), with the taxes as on the invoice:
    subtotal, each tax on the net amount, subtotal, each tax on net plus tax, total credited.
    With SSCL inside the customer's prices, the subtotal holds it and there is no SSCL row."""
    tax_lines = list(note.taxes.select_related("component"))
    subtotal = note.subtotal
    if note.invoice.sscl_in_price:
        hidden = [t for t in tax_lines if not t.on_tax and pricing.goes_inside(t.component)]
        subtotal += sum((t.amount for t in hidden), Decimal("0"))
        tax_lines = [t for t in tax_lines if t not in hidden]
    out = [("Subtotal", money(subtotal), True)]
    before = [t for t in tax_lines if not t.on_tax]
    for t in before:
        out.append((f"{t.label} {t.rate.normalize():f}%", money(t.amount), False))
    if before:
        with_levy = subtotal + sum((t.amount for t in before), Decimal("0"))
        out.append(("Subtotal", money(with_levy), True))
    for t in tax_lines:
        if t.on_tax:
            out.append((f"{t.label} {t.rate.normalize():f}%", money(t.amount), False))
    out.append(("Total credited", money(note.total_amount), True))
    return out


def render(note: CreditNote, *, compress: bool = True) -> bytes:
    """The printed note:
    in the layout of the template designer (its standard layout until one is saved)."""
    from apps.core import print_templates

    return render_with_layout(note, print_templates.layout_for("credit_note"), compress=compress)


def render_with_layout(note: CreditNote, layout: dict, *, compress: bool = True) -> bytes:
    """The note printed from a layout of the template designer (TD-04)."""
    from apps.core import print_layout

    from . import credit_note_layout

    widths = {b["key"]: b["w"] for b in layout["blocks"]}
    return print_layout.render(
        layout,
        credit_note_layout.contents(note, widths),
        table="lines",
        mark="" if note.status == CreditNote.Status.APPROVED else DRAFT_MARK,
        title=f"Credit note {note.number or 'draft'}",
        author=note.invoice.supplier_name,
        compress=compress,
    )
