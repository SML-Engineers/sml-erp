"""The goods return note's blocks for the template designer (TD-08). Each block prints one
part; the standard layout puts them where the printed note has always had them
(return_printing.py).

The note goes with the goods to the supplier and is signed by whoever takes them, so
everything on it stays except the letterhead: the title, the supplier, the return number
with our GRN, our PO, their delivery note and the vehicle, the reason, the lines and the
three signature lines."""

from xml.sax.saxutils import escape

from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph

from apps.core.models import Company
from apps.core.print_layout import ALIGN
from apps.sales.document_pdf import GRID, SHADE, qty
from apps.vouchers.printing import Table, _logo

from .models import SupplierReturn

# key, label shown in the designer, may it be hidden?
BLOCKS = [
    ("letterhead", "Letterhead (logo, name, address)", True),
    ("title", "Title: GOODS RETURN NOTE", False),
    ("supplier", "To: the supplier", False),
    ("facts", "Return No., date, our GRN and PO, delivery note, vehicle", False),
    ("reason", "Reason", False),
    ("lines", "Items returned", False),
    ("signatures", "Returned by / taken by / received by", False),
]

STANDARD = {
    "blocks": [
        {"key": "letterhead", "x": 0, "y": 0, "w": 182, "h": 24, "size": 9, "align": "center"},
        {"key": "title", "x": 0, "y": 26, "w": 182, "h": 10, "size": 18, "align": "right"},
        {"key": "supplier", "x": 0, "y": 38, "w": 90, "h": 30, "size": 9, "align": "left"},
        {"key": "facts", "x": 92, "y": 38, "w": 90, "h": 40, "size": 9, "align": "left"},
        {"key": "reason", "x": 0, "y": 81, "w": 182, "h": 10, "size": 9, "align": "left"},
        {"key": "lines", "x": 0, "y": 94, "w": 182, "h": 100, "size": 9, "align": "left"},
        {"key": "signatures", "x": 0, "y": 212, "w": 182, "h": 20, "size": 9, "align": "left"},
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


def contents(ret: SupplierReturn, widths: dict[str, float]) -> dict:
    """What each block shows for this return. `widths` gives each block's width in mm, for
    the tables inside blocks."""
    company = Company.objects.filter(pk=1).first()
    supplier = ret.supplier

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
        return [_p("GOODS RETURN NOTE", _style(size, align, bold=True))]

    def supplier_block(size, align):
        out = [_p("To:", _style(size - 1, align)), _p(supplier.name, _style(size, align, True))]
        if supplier.address:
            out.append(_p(supplier.address, _style(size, align)))
        return out

    def facts(size, align):
        bold, body = _style(size, "left", bold=True), _style(size, "left")
        width = widths["facts"] * mm
        receipt = ret.receipt
        rows = [
            ("Return No.", ret.number),
            ("Date", f"{ret.return_date:%d-%b-%Y}"),
            ("Our GRN", receipt.number),
            ("Our PO", receipt.purchase_order.label),  # testing T35: not "Your PO"
            ("Your delivery note", receipt.delivery_note_no or "–"),
            ("Vehicle", ret.vehicle_no or "–"),
        ]
        return [
            Table(
                [[_p(label, bold), _p(value, body)] for label, value in rows],
                colWidths=[34 * mm, width - 34 * mm],
                style=[("LEFTPADDING", (0, 0), (-1, -1), 0)],
            )
        ]

    def reason(size, align):
        return [_p(f"Reason: {ret.reason}", _style(size, align))]

    def lines(size, align):
        head = _style(size - 0.5, "center", bold=True)
        body, right = _style(size, "left"), _style(size, "right")
        rows = [
            [
                _p("Lot", head),
                _p("Item", head),
                _p("Description", head),
                _p("Qty", head),
                _p("UOM", head),
            ]
        ]
        for line in ret.lines.select_related("grn_line__item", "grn_line__po_line"):
            rows.append(
                [
                    _p(line.lot_no, body),
                    _p(line.grn_line.item.code, body),
                    _p(line.grn_line.po_line.description, body),
                    _p(qty(line.quantity), right),
                    _p(line.grn_line.item.unit, body),
                ]
            )
        width = widths["lines"] * mm
        return [
            Table(
                rows,
                colWidths=[width * w for w in (0.24, 0.16, 0.38, 0.12, 0.10)],
                repeatRows=1,
                style=[
                    ("BOX", (0, 0), (-1, -1), 0.8, GRID),
                    ("INNERGRID", (0, 0), (-1, -1), 0.4, GRID),
                    ("BACKGROUND", (0, 0), (-1, 0), SHADE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ],
            )
        ]

    def signatures(size, align):
        body = _style(size, "left")
        width = widths["signatures"] * mm
        dots = ".............................."
        return [
            Table(
                [
                    [_p(dots, body), _p(dots, body), _p(dots, body)],
                    [
                        _p("Returned by (Stores)", body),
                        _p("Goods taken by (name, NIC)", body),
                        _p("Received by the supplier", body),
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
        "reason": reason,
        "lines": lines,
        "signatures": signatures,
    }
