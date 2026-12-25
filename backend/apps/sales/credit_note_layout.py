"""The credit note's blocks for the template designer (TD-04). Like the tax invoice, a credit
note is a tax document: the boxes it needs (the title, its number and date with the invoice
it corrects, the supplier and the purchaser with their TINs, the reason, the lines credited
with each tax and the total, and the amount in words) can be moved and resized but never
hidden. The standard layout puts every block where the printed note has always had it
(credit_note_printing.py)."""

from xml.sax.saxutils import escape

from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph

from apps.core.models import Company
from apps.core.print_layout import ALIGN
from apps.vouchers.printing import Table, _logo

from .credit_note_printing import _day, printed_lines, total_rows
from .document_pdf import GRID, SHADE, money, qty
from .models import CreditNote

# key, label shown in the designer, may it be hidden?
BLOCKS = [
    ("letterhead", "Letterhead (logo, name, address)", True),
    ("title", "Title: CREDIT NOTE", False),
    ("number", "Credit note No and date, the invoice it corrects", False),
    ("parties", "Supplier and purchaser (TIN, name, address)", False),
    ("reason", "Reason", False),
    ("lines", "Items credited with taxes and total", False),
    ("words", "Amount in words", False),
    ("signatures", "Customer / Prepared By / Approved By", True),
]

STANDARD = {
    "blocks": [
        {"key": "letterhead", "x": 0, "y": 0, "w": 182, "h": 24, "size": 9, "align": "center"},
        {"key": "title", "x": 0, "y": 26, "w": 182, "h": 9, "size": 15, "align": "center"},
        {"key": "number", "x": 0, "y": 37, "w": 182, "h": 14, "size": 9, "align": "left"},
        {"key": "parties", "x": 0, "y": 51, "w": 182, "h": 26, "size": 9, "align": "left"},
        {"key": "reason", "x": 0, "y": 77, "w": 182, "h": 10, "size": 9, "align": "left"},
        {"key": "lines", "x": 0, "y": 90, "w": 182, "h": 100, "size": 9, "align": "left"},
        {"key": "words", "x": 0, "y": 193, "w": 182, "h": 10, "size": 9, "align": "left"},
        {"key": "signatures", "x": 0, "y": 217, "w": 182, "h": 16, "size": 9, "align": "left"},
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
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


BOX = [
    ("BOX", (0, 0), (-1, -1), 0.6, GRID),
    ("INNERGRID", (0, 0), (-1, -1), 0.4, GRID),
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
]


def contents(note: CreditNote, widths: dict[str, float]) -> dict:
    """What each block shows for this note. `widths` gives each block's width in mm, for the
    tables inside blocks."""
    company = Company.objects.filter(pk=1).first()
    invoice = note.invoice
    unit = "Rs" if invoice.currency.code == "LKR" else invoice.currency.code

    def halves(key):
        width = widths[key] * mm
        return [width / 2, width / 2]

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
        return [_p("CREDIT NOTE", _style(size, align, bold=True))]

    def number(size, align):
        bold, body = _style(size, "left", bold=True), _style(size, "left")
        return [
            Table(
                [
                    [
                        _p(f"Credit note No: {note.number or 'DRAFT'}", bold),
                        _p(f"Date: {_day(note.credit_date)}", bold),
                    ],
                    [
                        _p(f"Original tax invoice No: {invoice.number}", body),
                        _p(f"Invoice date: {_day(invoice.invoice_date)}", body),
                    ],
                ],
                colWidths=halves("number"),
                style=BOX,
            )
        ]

    def parties(size, align):
        small, bold, body = (
            _style(size - 1, "left"),
            _style(size, "left", bold=True),
            _style(size, "left"),
        )
        return [
            Table(
                [
                    [
                        [
                            _p("Supplier", small),
                            _p(f"TIN: {invoice.supplier_tin}", bold),
                            _p(invoice.supplier_name, bold),
                            _p(invoice.supplier_address, body),
                        ],
                        [
                            _p("Purchaser", small),
                            _p(f"TIN: {invoice.customer_tin or '–'}", bold),
                            _p(invoice.customer_name, bold),
                            _p(invoice.customer_address, body),
                        ],
                    ]
                ],
                colWidths=halves("parties"),
                style=BOX,
            )
        ]

    def reason(size, align):
        return [
            Table(
                [[_p(f"Reason: {note.get_kind_display()} – {note.reason}", _style(size, align))]],
                colWidths=[widths["reason"] * mm],
                style=BOX,
            )
        ]

    def lines(size, align):
        head, body = _style(size, "left", bold=True), _style(size, "left")
        right, right_bold = _style(size, "right"), _style(size, "right", bold=True)
        rows = [
            [
                _p("Product Code", head),
                _p("Description", head),
                _p("Qty", head),
                _p(f"Amount ({unit})", head),
            ]
        ]
        for line, amount in printed_lines(note):
            il = line.invoice_line
            per = "" if il.unit == "pcs" else f" {il.unit}"
            rows.append(
                [
                    _p(il.product_code, body),
                    _p(il.description, body),
                    _p(qty(line.quantity) + per if line.quantity else "", right),
                    _p(money(amount), right),
                ]
            )
        first_total = len(rows)
        for label, value, strong in total_rows(note):
            rows.append(
                [
                    "",
                    _p(label, head if strong else body),
                    "",
                    _p(value, right_bold if strong else right),
                ]
            )
        width = widths["lines"] * mm
        return [
            Table(
                rows,
                colWidths=[width * w for w in (0.15, 0.55, 0.12, 0.18)],
                repeatRows=1,
                style=[
                    ("BOX", (0, 0), (-1, -1), 0.8, GRID),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, GRID),
                    ("LINEBEFORE", (1, 0), (-1, first_total - 1), 0.4, GRID),
                    ("LINEABOVE", (0, first_total), (-1, first_total), 0.8, GRID),
                    ("BACKGROUND", (0, 0), (-1, 0), SHADE),
                    ("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), SHADE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ],
            )
        ]

    def words(size, align):
        return [_p(f"Amount in words: {note.amount_in_words}", _style(size, align, bold=True))]

    def signatures(size, align):
        body = _style(size, "left")
        width = widths["signatures"] * mm
        return [
            Table(
                [
                    [_p(".............................", body) for _ in range(3)],
                    [_p("Customer", body), _p("Prepared By", body), _p("Approved By", body)],
                ],
                colWidths=[width / 3] * 3,
            )
        ]

    return {
        "letterhead": letterhead,
        "title": title,
        "number": number,
        "parties": parties,
        "reason": reason,
        "lines": lines,
        "words": words,
        "signatures": signatures,
    }
