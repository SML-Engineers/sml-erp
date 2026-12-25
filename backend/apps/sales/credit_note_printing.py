"""The printed credit note (P2-06): the supplier's and customer's TIN, name and address as on
the original tax invoice, the credit note's number and date, the invoice it corrects (number
and date) and why; the lines credited (product code, description, quantity returned, amount);
the taxes on them as on the invoice (SSCL, subtotal, VAT; no SSCL row for a customer with
SSCL inside its prices) and the total credited, in figures
and words; signature lines. Dates MM/DD/YYYY, as on the tax invoice. A note not yet approved
carries a large DRAFT mark and no number."""

from decimal import Decimal
from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, SimpleDocTemplate, Spacer

from apps.accounting import taxes
from apps.vouchers.printing import Table

from . import pricing
from .document_pdf import GRID, MARGIN, MARK_COLOUR, SHADE, WIDTH, Styles, letterhead, money, qty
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
    """The printed note: in the layout saved in the template designer, if there is one."""
    from apps.core import print_templates

    layout = print_templates.layout_for("credit_note")
    if layout is not None:
        return render_with_layout(note, layout, compress=compress)
    return _standard(note, compress=compress)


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


def _standard(note: CreditNote, *, compress: bool = True) -> bytes:
    s = Styles()
    p = s.p
    invoice = note.invoice
    unit = "Rs" if invoice.currency.code == "LKR" else invoice.currency.code
    approved = note.status == CreditNote.Status.APPROVED
    story = letterhead(s) + [
        p("CREDIT NOTE", s.title.clone("centre_title", alignment=1)),
        Spacer(1, 3 * mm),
    ]
    box = [
        ("BOX", (0, 0), (-1, -1), 0.6, GRID),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, GRID),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    half = [WIDTH / 2, WIDTH / 2]
    story += [
        Table(
            [
                [
                    p(f"Credit note No: {note.number or 'DRAFT'}", s.bold),
                    p(f"Date: {_day(note.credit_date)}", s.bold),
                ],
                [
                    p(f"Original tax invoice No: {invoice.number}"),
                    p(f"Invoice date: {_day(invoice.invoice_date)}"),
                ],
            ],
            colWidths=half,
            style=box,
        ),
        Table(
            [
                [
                    [
                        p("Supplier", s.small),
                        p(f"TIN: {invoice.supplier_tin}", s.bold),
                        p(invoice.supplier_name, s.bold),
                        p(invoice.supplier_address),
                    ],
                    [
                        p("Purchaser", s.small),
                        p(f"TIN: {invoice.customer_tin or '–'}", s.bold),
                        p(invoice.customer_name, s.bold),
                        p(invoice.customer_address),
                    ],
                ]
            ],
            colWidths=half,
            style=box,
        ),
        Table(
            [[p(f"Reason: {note.get_kind_display()} – {note.reason}")]],
            colWidths=[WIDTH],
            style=box,
        ),
        Spacer(1, 4 * mm),
    ]
    rows = [
        [
            p("Product Code", s.head),
            p("Description", s.head),
            p("Qty", s.head),
            p(f"Amount ({unit})", s.head),
        ]
    ]
    for line, amount in printed_lines(note):
        il = line.invoice_line
        unit = "" if il.unit == "pcs" else f" {il.unit}"
        rows.append(
            [
                p(il.product_code),
                p(il.description),
                p(qty(line.quantity) + unit if line.quantity else "", s.right),
                p(money(amount), s.right),
            ]
        )
    first_total = len(rows)

    def total(label, value, strong=False):
        return [
            "",
            p(label, s.bold if strong else s.body),
            "",
            p(value, s.right_bold if strong else s.right),
        ]

    for label, value, strong in total_rows(note):
        rows.append(total(label, value, strong))
    story.append(
        Table(
            rows,
            colWidths=[WIDTH * 0.15, WIDTH * 0.55, WIDTH * 0.12, WIDTH * 0.18],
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
    )
    story += [
        Spacer(1, 3 * mm),
        p(f"Amount in words: {note.amount_in_words}", s.bold),
        Spacer(1, 14 * mm),
        KeepTogether(
            [
                Table(
                    [
                        [p(".............................") for _ in range(3)],
                        [p("Customer"), p("Prepared By"), p("Approved By")],
                    ],
                    colWidths=[WIDTH / 3] * 3,
                )
            ]
        ),
    ]

    def on_page(canvas, document):
        if approved:
            return
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 46)
        canvas.setFillColor(MARK_COLOUR)
        canvas.translate(A4[0] / 2, A4[1] / 2)
        canvas.rotate(40)
        canvas.drawCentredString(0, 0, DRAFT_MARK)
        canvas.restoreState()

    buffer = BytesIO()
    SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=f"Credit note {note.number or 'draft'}",
        author=invoice.supplier_name,
        pageCompression=1 if compress else 0,
    ).build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buffer.getvalue()
