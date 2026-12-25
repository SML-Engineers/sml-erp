"""The printed quotation (backlog P15-07, spec 5.1), in the layout of SML's own quotation
(sample QL26061501, received 31 Oct 2026), improved:

- letterhead: logo, company name, address, phone, fax and email;
- "Name / Address" of the customer on the left; QUOTATION, Our Ref and the date on the right;
- the lines in a boxed table (description, quantity, unit price and total in the quotation's
  currency), with the drawing number, quantity breaks, minimum order and tooling shown in
  the description;
- the discount (P15-07b), SSCL and its rate, Subtotal, VAT and its rate, Total; the exchange
  rate for an export quotation;
- payment terms, quotation validity in days, delivery term (Incoterm) and lead time;
- "We assure our Best Service at all times", the Managing Director's signature line and the
  slogan "Excellence through expertise". No SVAT line (the scheme ended on 1 Oct 2025).

The customer's copy holds no costing: it is built from the quotation alone. Until the
Director approves it, every page carries a large NOT APPROVED – DRAFT mark (P15-06); a
quotation replaced by a revision, lost or expired says so instead. The layout itself is
shared with the proforma (document_pdf.py).
"""

from decimal import Decimal

from . import workflow
from .document_pdf import (
    Document,
    Line,
    build,
    customer_lines,
    lead_time_words,
    money,
    qty,
    taxes_by_component,
)
from .models import Quotation

S = Quotation.Status
MARKS = {
    S.DRAFT: "NOT APPROVED – DRAFT",
    S.AWAITING_APPROVAL: "NOT APPROVED – DRAFT",
    S.REVISED: "REPLACED BY A REVISION",
    S.LOST: "NOT VALID",
    S.EXPIRED: "EXPIRED",
}


def mark_for(quotation: Quotation) -> str:
    """The large mark across the page, or "" for an approved quotation."""
    if workflow.is_final(quotation):
        return ""
    return MARKS.get(quotation.status, "NOT APPROVED – DRAFT")


def tax_summary(quotation: Quotation):
    """The taxes as printed: with SSCL inside the customer's price, VAT alone."""
    return taxes_by_component(
        quotation.lines.select_related("tax_code"),
        quotation.quote_date,
        inside=quotation.sscl_in_price,
        discount_pct=quotation.discount_pct,
        hide_inside=True,
    )


def _set_text(line) -> str:
    """The parts of a set under its description (owner, 25 Dec 2026: "1 set = 3 pcs")."""
    parts = list(line.set_parts.order_by("line_no"))
    units = {p.unit for p in parts}
    total = sum((p.qty_per_set for p in parts), Decimal("0"))
    text = f"\n1 set = {qty(total)} {units.pop()}:" if len(units) == 1 else "\nEach set holds:"
    for p in parts:
        text += f"\n  {qty(p.qty_per_set)} × {p.description}"
        if p.drawing_no:
            text += (
                f" (drawing {p.drawing_no}"
                + (f" rev {p.drawing_rev}" if p.drawing_rev else "")
                + ")"
            )
    return text


def document(quotation: Quotation) -> Document:
    currency = quotation.currency.code
    customer = quotation.customer
    reference = quotation.number + (f" Rev {quotation.revision}" if quotation.revision else "")
    lines = []
    inside = quotation.sscl_in_price
    shown = customer_lines(
        quotation.lines.filter(set_line__isnull=True)
        .prefetch_related("breaks")
        .select_related("tax_code"),
        quotation.quote_date,
        inside=inside,
        discount_pct=quotation.discount_pct,
    )
    discount_total = net_total = Decimal("0")
    for line, unit_price, amount, discount in shown:
        discount_total += discount
        net_total += amount - discount
        text = line.description
        if line.drawing_no:
            text += f"\nDrawing {line.drawing_no}" + (
                f" rev {line.drawing_rev}" if line.drawing_rev else ""
            )
        if line.is_tooling:
            text += "\n(Tooling – charged once)"
        if line.is_set:
            text += _set_text(line)
        for b in line.breaks.all():
            text += f"\nFor {qty(b.quantity)} {line.unit}: {currency} {money(b.unit_price)} each"
        if line.min_order_qty:
            text += f"\nMinimum order: {qty(line.min_order_qty)} {line.unit}"
        how_many = qty(line.quantity) + ("" if line.unit == "pcs" else f" {line.unit}")
        lines.append(Line(text, how_many, unit_price, amount))
    before, after = tax_summary(quotation)
    validity = (quotation.valid_until - quotation.quote_date).days
    terms = [
        ("Payment Terms", quotation.payment_terms),
        ("Quotation Validity", f"{validity:02d} Days (until {quotation.valid_until:%d-%b-%Y})"),
        ("Delivery Term", quotation.incoterm),
    ]
    if quotation.delivery_lead_time:
        terms.append(("Delivery Time", lead_time_words(quotation.delivery_lead_time)))
    return Document(
        title="QUOTATION",
        reference=reference,
        when=quotation.quote_date,
        customer_name=customer.name,
        customer_address=customer.billing_address,
        customer_vat=customer.vat_no,
        attention=quotation.contact.name if quotation.contact else "",
        other_refs=[f"Your Ref: {quotation.enquiry_ref}"] if quotation.enquiry_ref else [],
        currency=currency,
        lines=lines,
        discount_pct=quotation.discount_pct,
        discount_total=discount_total,
        net_total=net_total,
        taxes_before=before,
        taxes_after=after,
        total=quotation.total_amount,
        exchange_rate=quotation.exchange_rate,
        rate_date=quotation.rate_date,
        terms=terms,
        notes=quotation.notes,
        mark=mark_for(quotation),
        pdf_title=f"Quotation {reference}",
    )


def render(quotation: Quotation, *, compress: bool = True) -> bytes:
    """The PDF: in the layout saved in the template designer, if there is one. Tests read it
    uncompressed to check what text it holds."""
    from apps.core import print_templates

    layout = print_templates.layout_for("quotation")
    if layout is not None:
        return render_with_layout(quotation, layout, compress=compress)
    return build(document(quotation), compress=compress)


def render_with_layout(quotation: Quotation, layout: dict, *, compress: bool = True) -> bytes:
    """The quotation printed from a layout of the template designer (TD-05)."""
    from . import document_layout

    return document_layout.render(document(quotation), layout, compress=compress)
