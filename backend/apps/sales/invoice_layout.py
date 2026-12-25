"""The tax invoice's blocks for the template designer (TD-03; owner, 13 Nov 2026: the tax
invoice keeps its required boxes). The boxes the Inland Revenue requires (Gazette 2481/22,
spec 6.1) can be moved and resized but never hidden: the title, the date and number, the
supplier and the purchaser with their TINs, the date and place of supply, the lines with
each tax and the total, and the amount in words. The standard layout puts every block where
the printed invoice has always had it (invoice_printing.py)."""

from xml.sax.saxutils import escape

from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph

from apps.core import print_layout
from apps.core.models import Company
from apps.core.print_layout import ALIGN
from apps.vouchers.printing import Table, _logo

from .document_pdf import GRID, SHADE, money, qty
from .invoice_printing import _day, currency_unit, exchange_text, parties, printed_lines, total_rows
from .models import TaxInvoice

# key, label shown in the designer, may it be hidden?
# The company details its letterhead shows unless the template ticks others (owner, 25 Dec
# 2026). The supplier's TIN, name and address the law asks for are in "parties", always.
STANDARD_DETAILS: set[str] = set()  # the email is printed as issued, in letterhead()

BLOCKS = [
    ("letterhead", "Letterhead (logo, name, email)", True),
    ("title", "Title: TAX INVOICE", False),
    ("number", "Date of invoice and Tax Invoice No", False),
    ("parties", "Supplier and purchaser (TIN, name, address)", False),
    ("supply", "Date and place of supply, terms, due date", False),
    ("lines", "Items table with taxes and total", False),
    ("words", "Amount in words", False),
    ("notes", "Additional information", True),
    ("signatures", "Customer / Prepared By / Checked By", True),
]

STANDARD = {
    "blocks": [
        {"key": "letterhead", "x": 0, "y": 0, "w": 182, "h": 20, "size": 9, "align": "center"},
        {"key": "title", "x": 0, "y": 22, "w": 182, "h": 9, "size": 15, "align": "center"},
        {"key": "number", "x": 0, "y": 33, "w": 182, "h": 8, "size": 9, "align": "left"},
        {"key": "parties", "x": 0, "y": 41, "w": 182, "h": 30, "size": 9, "align": "left"},
        {"key": "supply", "x": 0, "y": 71, "w": 182, "h": 14, "size": 9, "align": "left"},
        {"key": "lines", "x": 0, "y": 88, "w": 182, "h": 100, "size": 9, "align": "left"},
        {"key": "words", "x": 0, "y": 191, "w": 182, "h": 12, "size": 9, "align": "left"},
        {"key": "notes", "x": 0, "y": 204, "w": 182, "h": 14, "size": 9, "align": "left"},
        {"key": "signatures", "x": 0, "y": 224, "w": 182, "h": 16, "size": 9, "align": "left"},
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


def contents(invoice: TaxInvoice, widths: dict[str, float]) -> dict:
    """What each block shows for this invoice. `widths` gives each block's width in mm, for
    the tables inside blocks."""
    company = Company.objects.filter(pk=1).first()
    supplier, buyer = parties(invoice)
    unit = currency_unit(invoice)

    def halves(key):
        width = widths[key] * mm
        return [width / 2, width / 2]

    def letterhead(size, align):
        lines = [_p(supplier["name"].upper(), _style(size + 6, "center", bold=True))]
        # The email as the invoice was issued with; other details ticked in the template are
        # the company's own.
        if supplier["email"] and print_layout.shows("email", True):
            lines.append(_p(supplier["email"], _style(size, "center")))
        if company:
            lines += print_layout.company_lines(
                company, _p, _style(size, "center"), STANDARD_DETAILS, skip=("email",)
            )
        logo = _logo(company, 18 * mm) if company else None
        width = widths["letterhead"] * mm
        return [
            Table(
                [[logo or "", lines]],
                colWidths=[26 * mm, width - 26 * mm],
                style=[
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ],
            )
        ]

    def title(size, align):
        return [_p("TAX INVOICE", _style(size, align, bold=True))]

    def number(size, align):
        bold = _style(size, "left", bold=True)
        return [
            Table(
                [
                    [
                        _p(f"Date of invoice: {_day(invoice.invoice_date)}", bold),
                        _p(f"Tax Invoice No: {invoice.number or 'DRAFT'}", bold),
                    ]
                ],
                colWidths=halves("number"),
                style=BOX,
            )
        ]

    def parties_block(size, align):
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
                            _p(f"TIN: {supplier['tin']}", bold),
                            _p(supplier["name"], bold),
                            _p(supplier["address"], body),
                            _p(
                                f"Telephone: {supplier['phone']}" if supplier["phone"] else "",
                                body,
                            ),
                        ],
                        [
                            _p("Purchaser", small),
                            _p(f"TIN: {buyer['tin']}" if buyer["tin"] else "TIN: –", bold),
                            _p(buyer["name"], bold),
                            _p(buyer["address"], body),
                        ],
                    ]
                ],
                colWidths=halves("parties"),
                style=BOX,
            )
        ]

    def supply(size, align):
        body = _style(size, "left")
        return [
            Table(
                [
                    [
                        _p(f"Date of supply: {_day(invoice.supply_date)}", body),
                        _p(f"Place of supply: {invoice.place_of_supply}", body),
                    ],
                    [
                        _p(f"Terms: {invoice.terms}", body),
                        _p(f"Due date: {_day(invoice.due_date)}", body),
                    ],
                ],
                colWidths=halves("supply"),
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
                _p("PO No", head),
                _p(f"Rate ({unit})", head),
                _p("Qty", head),
                _p(f"Amount ({unit})", head),
            ]
        ]
        items = printed_lines(invoice)
        for line, line_rate, amount, _ in items:
            per = "" if line.unit == "pcs" else f" {line.unit}"
            rows.append(
                [
                    _p(line.product_code, body),
                    _p(line.description, body),
                    _p(line.po_no, body),
                    _p(money(line_rate), right),
                    _p(qty(line.quantity) + per, right),
                    _p(money(amount), right),
                ]
            )
        for label, value, strong, code, rate in total_rows(invoice):
            rows.append(
                [
                    _p(code, body),
                    _p(label, head if strong else body),
                    "",
                    _p(rate, right),
                    "",
                    _p(value, right_bold if strong else right),
                ]
            )
        first_total = len(items) + 1
        width = widths["lines"] * mm
        return [
            Table(
                rows,
                colWidths=[width * w for w in (0.13, 0.33, 0.17, 0.13, 0.09, 0.15)],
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
        out = [_p(f"Amount in words: {invoice.amount_in_words}", _style(size, align, bold=True))]
        if exchange_text(invoice):
            out.append(_p(exchange_text(invoice), _style(size - 1, align)))
        return out

    def notes(size, align):
        if not invoice.notes:
            return []
        return [
            _p("Additional information", _style(size - 1, align)),
            _p(invoice.notes, _style(size, align)),
        ]

    def signatures(size, align):
        body = _style(size, "left")
        width = widths["signatures"] * mm
        return [
            Table(
                [
                    [_p(".............................", body) for _ in range(3)],
                    [_p("Customer", body), _p("Prepared By", body), _p("Checked By", body)],
                ],
                colWidths=[width / 3] * 3,
            )
        ]

    return {
        "letterhead": letterhead,
        "title": title,
        "number": number,
        "parties": parties_block,
        "supply": supply,
        "lines": lines,
        "words": words,
        "notes": notes,
        "signatures": signatures,
    }
