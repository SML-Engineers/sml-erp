"""The purchase order's blocks for the template designer (TD-07). Each block prints one part;
the standard layout puts them where the printed PO has always had them (printing.py).

What the supplier needs and what protects us stays on it: the title, the supplier, the PO
number with the date and pay terms, the delivery date and place, the lines, the totals and
our instructions (our PO number on every invoice; payment only up to the PO). The
letterhead, the notes, "Yours Faithfully" and the signature lines may be hidden."""

from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph

from apps.core.models import Company
from apps.core.print_layout import ALIGN
from apps.sales.document_pdf import GRID, SHADE, SIGNATORY, money, qty, rate
from apps.vouchers.printing import Table, _logo

from .models import PurchaseOrder

# key, label shown in the designer, may it be hidden?
BLOCKS = [
    ("letterhead", "Letterhead (logo, name, address)", True),
    ("title", "Title: PURCHASE ORDER", False),
    ("supplier", "To: the supplier", False),
    ("facts", "P.O. No., date, pay mode and pay terms", False),
    ("delivery", "Delivery date and deliver to", False),
    ("lines", "Items table", False),
    ("instructions", "Our instructions to the supplier", False),
    ("totals", "Subtotal, taxes and Grand Total", False),
    ("notes", "Notes", True),
    ("closing", "Yours Faithfully and the company", True),
    ("signatures", "Managing Director / Checked By", True),
]

STANDARD = {
    "blocks": [
        {"key": "letterhead", "x": 0, "y": 0, "w": 182, "h": 24, "size": 9, "align": "center"},
        {"key": "title", "x": 0, "y": 26, "w": 182, "h": 10, "size": 18, "align": "right"},
        {"key": "supplier", "x": 0, "y": 38, "w": 100, "h": 28, "size": 9, "align": "left"},
        {"key": "facts", "x": 0, "y": 66, "w": 100, "h": 30, "size": 9, "align": "left"},
        {"key": "delivery", "x": 105, "y": 38, "w": 77, "h": 30, "size": 9, "align": "left"},
        {"key": "lines", "x": 0, "y": 99, "w": 182, "h": 85, "size": 9, "align": "left"},
        {"key": "instructions", "x": 0, "y": 188, "w": 96, "h": 26, "size": 9, "align": "left"},
        {"key": "totals", "x": 100, "y": 188, "w": 82, "h": 30, "size": 9, "align": "left"},
        {"key": "notes", "x": 0, "y": 216, "w": 96, "h": 16, "size": 9, "align": "left"},
        {"key": "closing", "x": 0, "y": 233, "w": 96, "h": 10, "size": 9, "align": "left"},
        {"key": "signatures", "x": 0, "y": 250, "w": 182, "h": 16, "size": 9, "align": "left"},
    ],
    "table_height": "fixed",
}


def _style(size: float, align: str, bold: bool = False, name: str = "b") -> ParagraphStyle:
    return ParagraphStyle(
        name,
        fontName="Helvetica-Bold" if bold else "Helvetica",
        fontSize=size,
        leading=size * 1.25,
        alignment=ALIGN[align],
    )


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)


def contents(order: PurchaseOrder, widths: dict[str, float]) -> dict:
    """What each block shows for this order. `widths` gives each block's width in mm, for
    the tables inside blocks."""
    from .printing import INSTRUCTIONS, _taxes, grand_total_label, printed_total, vat_left_off

    company = Company.objects.filter(pk=1).first()
    company_name = company.name if company else ""
    currency = order.currency.code
    supplier = order.supplier

    def letterhead(size, align):
        style = _style(size, "center")
        lines = []
        if company:
            lines.append(_p(company.name.upper(), _style(size + 6, "center", bold=True)))
            if company.address:
                lines.append(_p(company.address, style))
            contact = ", ".join(
                x
                for x in (
                    f"Tel: {company.phone}" if company.phone else "",
                    f"Email: {company.email}" if company.email else "",
                )
                if x
            )
            if contact:
                lines.append(_p(contact, style))
            if company.vat_no:
                lines.append(_p(f"VAT No: {company.vat_no}", style))
        logo = _logo(company, 20 * mm) if company else None
        width = widths["letterhead"] * mm
        return [
            Table(
                [[logo or "", lines]],
                colWidths=[28 * mm, width - 28 * mm],
                style=[
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ],
            )
        ]

    def title(size, align):
        return [_p("PURCHASE ORDER", _style(size, align, bold=True))]

    def supplier_block(size, align):
        small = _style(size - 1, align)
        out = [_p("To:", small), _p(supplier.name, _style(size, align, bold=True))]
        if supplier.address:
            out.append(_p(supplier.address, _style(size, align)))
        if supplier.vat_no:
            out.append(_p(f"VAT No: {supplier.vat_no}", small))
        return out

    def facts(size, align):
        bold, body = _style(size, "left", bold=True), _style(size, "left")
        width = widths["facts"] * mm
        return [
            Table(
                [
                    [_p("P.O. No.", bold), _p(order.label, body)],
                    [_p("Date", bold), _p(f"{order.po_date:%d-%b-%Y}", body)],
                    [_p("Pay Mode", bold), _p(order.get_pay_mode_display(), body)],
                    [_p("Pay Terms", bold), _p(order.payment_terms or "–", body)],
                ],
                colWidths=[26 * mm, width - 26 * mm],
                style=[("LEFTPADDING", (0, 0), (-1, -1), 0)],
            )
        ]

    def delivery(size, align):
        style = _style(size, align)
        out = []
        if order.delivery_date:
            out.append(_p(f"Delivery Date: {order.delivery_date:%d-%b-%Y}", style))
        return out + [_p("Deliver to:", _style(size - 1, align)), _p(order.deliver_to, style)]

    def lines(size, align):
        head = _style(size - 0.5, "center", bold=True)
        body, right = _style(size, "left"), _style(size, "right")
        rows = [
            [
                _p("Item", head),
                _p("Description", head),
                _p("UOM", head),
                _p("Qty", head),
                _p(f"Rate\n{currency}", head),
                _p(f"Amount\n{currency}", head),
            ]
        ]
        for line in order.lines.select_related("item"):
            rows.append(
                [
                    _p(line.item.code, body),
                    _p(line.description, body),
                    _p(line.unit, right),
                    _p(qty(line.quantity), right),
                    _p(money(line.unit_price), right),
                    _p(money(line.amount), right),
                ]
            )
        width = widths["lines"] * mm
        story = [
            Table(
                rows,
                colWidths=[width * w for w in (0.14, 0.38, 0.08, 0.11, 0.13, 0.16)],
                repeatRows=1,
                style=[
                    ("BOX", (0, 0), (-1, -1), 0.8, GRID),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, GRID),
                    ("LINEBEFORE", (1, 0), (-1, -1), 0.4, GRID),
                    ("BACKGROUND", (0, 0), (-1, 0), SHADE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ],
            )
        ]
        if currency != "LKR":
            text = f"Exchange rate: 1 {currency} = LKR {order.exchange_rate.normalize():f}"
            story.append(_p(text, _style(size - 1, "left")))
        return story

    def instructions(size, align):
        return [_p(text, _style(size, align)) for text in INSTRUCTIONS]

    def totals(size, align):
        bold, right = _style(size, "left", bold=True), _style(size, "right")
        rows = [[_p("Subtotal", bold), _p(f"{currency} {money(order.subtotal)}", right)]]
        found = _taxes(order, printed=True)
        for (code, tax_rate, _base), amount in found.items():
            rows.append(
                [
                    _p(f"{code} Total ({rate(tax_rate)})", bold),
                    _p(f"{currency} {money(amount)}", right),
                ]
            )
        if not found and not vat_left_off(order):
            rows.append([_p("Tax", bold), _p(f"{currency} {money(Decimal('0'))}", right)])
        rows.append(
            [
                _p(grand_total_label(order), _style(size + 3, "left", bold=True)),
                _p(
                    f"{currency} {money(printed_total(order))}",
                    _style(size + 1, "right", bold=True),
                ),
            ]
        )
        width = widths["totals"] * mm
        return [
            Table(
                rows,
                colWidths=[width * 0.48, width * 0.52],
                style=[
                    ("BOX", (0, 0), (-1, -1), 0.8, GRID),
                    ("LINEBELOW", (0, 0), (-1, -3), 0.4, GRID),
                    ("LINEABOVE", (0, -1), (-1, -1), 0.8, GRID),
                ],
            )
        ]

    def notes(size, align):
        if not order.notes:
            return []
        return [_p("Notes", _style(size, align, bold=True)), _p(order.notes, _style(size, align))]

    def closing(size, align):
        style = _style(size, align)
        return [_p("Yours Faithfully,", style), _p(company_name.upper(), style)]

    def signatures(size, align):
        body = _style(size, "left")
        width = widths["signatures"] * mm
        dots = ".................................."
        return [
            Table(
                [
                    [_p(dots, body), _p(dots, body), ""],
                    [
                        _p(SIGNATORY, body),
                        _p("Checked By", body),
                        _p(f"Date {order.po_date:%d-%b-%Y}", _style(size, "right")),
                    ],
                ],
                colWidths=[width / 3] * 3,
                style=[("LEFTPADDING", (0, 0), (-1, -1), 0)],
            )
        ]

    return {
        "letterhead": letterhead,
        "title": title,
        "supplier": supplier_block,
        "facts": facts,
        "delivery": delivery,
        "lines": lines,
        "instructions": instructions,
        "totals": totals,
        "notes": notes,
        "closing": closing,
        "signatures": signatures,
    }
