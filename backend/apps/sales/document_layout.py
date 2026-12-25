"""The blocks of SML's printed sales documents for the template designer (TD-05): the
quotation first, the proforma next; both are built from the same `Document`
(document_pdf.py). Each block prints one part; the standard layout puts them where the
printed documents have always had them.

The parts the customer needs to read the offer stay on it: the customer, the title with
Our Ref and the date, the lines with each tax and the total, and the terms (payment,
validity, delivery). The letterhead, the notes, the closing lines with the signature and
the slogan may be hidden."""

from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from apps.core.models import Company
from apps.core.print_layout import ALIGN
from apps.vouchers.printing import Table, _logo

from .document_pdf import GRID, SHADE, SIGNATORY, SLOGAN, Document, money, rate

# key, label shown in the designer, may it be hidden?
BLOCKS = [
    ("letterhead", "Letterhead (logo, name, address)", True),
    ("customer", "Customer: name, address, attention", False),
    ("title", "Title (e.g. QUOTATION)", False),
    ("refs", "Our Ref, date and your reference", False),
    ("lines", "Items table with taxes and total", False),
    ("terms", "Terms (payment, validity, delivery) and bank details", False),
    ("notes", "Notes", True),
    ("closing", "Closing lines and signature", True),
    ("slogan", "Slogan", True),
]

STANDARD = {
    "blocks": [
        {"key": "letterhead", "x": 0, "y": 0, "w": 182, "h": 24, "size": 9, "align": "center"},
        {"key": "customer", "x": 0, "y": 27, "w": 109, "h": 32, "size": 9, "align": "left"},
        {"key": "title", "x": 110, "y": 27, "w": 72, "h": 10, "size": 18, "align": "right"},
        {"key": "refs", "x": 110, "y": 38, "w": 72, "h": 21, "size": 9, "align": "right"},
        {"key": "lines", "x": 0, "y": 62, "w": 182, "h": 100, "size": 9, "align": "left"},
        {"key": "terms", "x": 0, "y": 166, "w": 182, "h": 24, "size": 9, "align": "left"},
        {"key": "notes", "x": 0, "y": 193, "w": 182, "h": 20, "size": 9, "align": "left"},
        {"key": "closing", "x": 0, "y": 216, "w": 182, "h": 34, "size": 9, "align": "left"},
        {"key": "slogan", "x": 0, "y": 253, "w": 182, "h": 8, "size": 11, "align": "center"},
    ],
    "table_height": "fixed",
}

# The proforma has more references (your PO, the quotation), more terms (ports) and the
# bank details for the advance, so its boxes are taller and its table starts lower.
PROFORMA_STANDARD = {
    "blocks": [
        {"key": "letterhead", "x": 0, "y": 0, "w": 182, "h": 24, "size": 9, "align": "center"},
        {"key": "customer", "x": 0, "y": 27, "w": 109, "h": 35, "size": 9, "align": "left"},
        {"key": "title", "x": 110, "y": 27, "w": 72, "h": 10, "size": 18, "align": "right"},
        {"key": "refs", "x": 110, "y": 38, "w": 72, "h": 24, "size": 9, "align": "right"},
        {"key": "lines", "x": 0, "y": 65, "w": 182, "h": 80, "size": 9, "align": "left"},
        {"key": "terms", "x": 0, "y": 148, "w": 182, "h": 52, "size": 9, "align": "left"},
        {"key": "notes", "x": 0, "y": 203, "w": 182, "h": 18, "size": 9, "align": "left"},
        {"key": "closing", "x": 0, "y": 223, "w": 182, "h": 34, "size": 9, "align": "left"},
        {"key": "slogan", "x": 0, "y": 259, "w": 182, "h": 8, "size": 11, "align": "center"},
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


def contents(doc: Document, widths: dict[str, float]) -> dict:
    """What each block shows for this document. `widths` gives each block's width in mm,
    for the tables inside blocks."""
    company = Company.objects.filter(pk=1).first()
    currency = doc.currency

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

    def customer(size, align):
        small = _style(size - 1, align)
        out = [_p("Name / Address", small), _p(doc.customer_name, _style(size, align, bold=True))]
        if doc.customer_address:
            out.append(_p(doc.customer_address, _style(size, align)))
        if doc.attention:
            out.append(_p(f"Attention: {doc.attention}", small))
        if doc.customer_vat:
            out.append(_p(f"VAT No: {doc.customer_vat}", small))
        return out

    def title(size, align):
        return [_p(doc.title, _style(size, align, bold=True))]

    def refs(size, align):
        style = _style(size, align)
        out = [_p(f"Our Ref: {doc.reference}", style), _p(f"Date: {doc.when:%d-%b-%Y}", style)]
        return out + [_p(ref, style) for ref in doc.other_refs]

    def lines(size, align):
        head = _style(size - 0.5, "center", bold=True)
        body, bold = _style(size, "left"), _style(size, "left", bold=True)
        right, right_bold = _style(size, "right"), _style(size + 1, "right", bold=True)
        rows = [
            [
                _p("Description", head),
                _p("Qty", head),
                _p(f"Unit Price\n{currency}", head),
                _p(f"Total\n{currency}", head),
            ]
        ]
        for line in doc.lines:
            rows.append(
                [
                    _p(line.text, body),
                    _p(line.quantity, right),
                    _p(money(line.unit_price), right),
                    _p(money(line.amount), right),
                ]
            )
        if doc.discount_total:
            rows.append(
                [
                    _p(f"Discount – {rate(doc.discount_pct)}", body),
                    "",
                    _p(f"-{rate(doc.discount_pct)}", right),
                    _p(f"-{money(doc.discount_total)}", right),
                ]
            )
        subtotal = doc.net_total + sum(doc.taxes_before.values(), Decimal("0"))
        for (code, tax_rate), amount in doc.taxes_before.items():
            rows.append([_p(code, body), "", _p(rate(tax_rate), right), _p(money(amount), right)])
        # Testing T6: this line includes SSCL, so it is named for what VAT is charged on.
        label = "Amount before VAT" if doc.taxes_after else "Subtotal"
        rows.append([_p(label, bold), "", "", _p(money(subtotal), right_bold)])
        for (code, tax_rate), amount in doc.taxes_after.items():
            rows.append(
                [
                    _p(f"{code} ({rate(tax_rate)})", body),
                    "",
                    "",
                    _p(f"{currency} {money(amount)}", right),
                ]
            )
        rows.append(
            [
                _p("Total", _style(size + 3, "left", bold=True)),
                "",
                "",
                _p(f"{currency} {money(doc.total)}", right_bold),
            ]
        )
        end = len(rows) - 1
        width = widths["lines"] * mm
        story = [
            Table(
                rows,
                colWidths=[width * w for w in (0.55, 0.1, 0.17, 0.18)],
                repeatRows=1,
                style=[
                    ("BOX", (0, 0), (-1, -1), 0.8, GRID),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, GRID),
                    ("LINEBEFORE", (1, 0), (-1, -1), 0.4, GRID),
                    ("BACKGROUND", (0, 0), (-1, 0), SHADE),
                    ("LINEABOVE", (0, end), (-1, end), 0.8, GRID),
                    ("BACKGROUND", (0, end), (-1, end), SHADE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ],
            )
        ]
        if currency != "LKR":
            text = f"Exchange rate used: 1 {currency} = LKR {doc.exchange_rate.normalize():f}"
            if doc.rate_date:
                text += f" ({doc.rate_date:%d-%b-%Y})"
            story.append(_p(text, _style(size - 1, "left")))
        for text in doc.after_totals:
            story.append(_p(text, bold))
        return story

    def terms(size, align):
        bold, body = _style(size, "left", bold=True), _style(size, "left")
        width = widths["terms"] * mm
        story = []
        if doc.terms:
            story.append(
                Table(
                    [[_p(f"{label}:", bold), _p(value or "–", body)] for label, value in doc.terms],
                    colWidths=[38 * mm, width - 38 * mm],
                    style=[
                        ("BOX", (0, 0), (-1, -1), 0.6, GRID),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ],
                )
            )
        for label, rows in doc.boxes:
            story.append(Spacer(1, 2 * mm))
            story.append(
                Table(
                    [[_p(label, bold)]] + [[_p(row, body)] for row in rows],
                    colWidths=[width],
                    style=[("BOX", (0, 0), (-1, -1), 0.6, GRID)],
                )
            )
        return story

    def notes(size, align):
        if not doc.notes:
            return []
        return [_p("Notes", _style(size, align, bold=True)), _p(doc.notes, _style(size, align))]

    def closing(size, align):
        style = _style(size, align)
        return [
            _p("We assure our Best Service at all times.", style),
            Spacer(1, 3 * mm),
            _p("Thanking you,", style),
            _p("Yours Sincerely,", style),
            Spacer(1, 10 * mm),
            _p("..................................", style),
            _p(SIGNATORY, style),
        ]

    def slogan(size, align):
        style = _style(size, align, bold=True)
        style.fontName = "Helvetica-BoldOblique"
        return [_p(SLOGAN, style)]

    return {
        "letterhead": letterhead,
        "customer": customer,
        "title": title,
        "refs": refs,
        "lines": lines,
        "terms": terms,
        "notes": notes,
        "closing": closing,
        "slogan": slogan,
    }


def render(doc: Document, layout: dict, *, compress: bool = True) -> bytes:
    """A sales document printed from a layout of the template designer."""
    from apps.core import print_layout

    from .document_pdf import Styles, letterhead

    widths = {b["key"]: b["w"] for b in layout["blocks"]}
    s = Styles()
    return print_layout.render(
        layout,
        contents(doc, widths),
        table="lines",
        mark=doc.mark,
        title=doc.pdf_title or f"{doc.title.title()} {doc.reference}",
        author=company_name(),
        compress=compress,
        # Pages that follow the document (the proforma's packing list), as printed today.
        extra_pages=[letterhead(s) + page(s) for page in doc.extra_pages],
    )


def company_name() -> str:
    company = Company.objects.filter(pk=1).first()
    return company.name if company else ""
