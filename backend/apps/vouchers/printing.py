"""The printed payment voucher (spec 4.4): company letterhead, payee and bank details,
invoice lines with account and division, tax, total in figures and words, payment details,
and who prepared, checked and approved it with dates and times from the approval log.

A4 by default, A5 on request. Reprints say "COPY"; a voucher not yet approved by the Director
says "NOT APPROVED"; a deleted, cancelled or amended (replaced) one says so, so none of them
can pass for an approved voucher to be paid.
"""

from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, A5
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer
from reportlab.platypus import Table as _Table

from apps.core import approvals, print_layout
from apps.core.models import ApprovalLog, Company, PrintImage
from apps.core.words import amount_in_words

from .models import Voucher, VoucherPrint


def Table(*args, **kwargs):  # noqa: N802 - reportlab's name, always aligned left here
    return _Table(*args, hAlign="LEFT", **kwargs)


APPROVED = (Voucher.Status.DIRECTOR_APPROVED, Voucher.Status.PARTLY_PAID, Voucher.Status.PAID)
GREY = colors.HexColor("#555555")
LINE = colors.HexColor("#999999")


def _when(value) -> str:
    return timezone.localtime(value).strftime("%d/%m/%Y %H:%M") if value else ""


def _money(value: Decimal) -> str:
    return f"{value:,.2f}"


def signatures(voucher: Voucher) -> dict:
    """Prepared, checked and approved: the latest round of the approval log. A change sent
    back by the Director cancels the approvals before it."""
    prepared = checked = approved = None
    for row in approvals.history("voucher", voucher.pk):
        if row.action == ApprovalLog.Action.SUBMIT:
            prepared, checked, approved = row, None, None
        elif row.action == ApprovalLog.Action.SEND_DOWN:
            checked = approved = None
        elif row.action == ApprovalLog.Action.APPROVE:
            if row.level == 2:
                checked = row
            else:
                approved = row
    return {"prepared": prepared, "checked": checked, "approved": approved}


def _logo(company: Company, height: float):
    """The logo at this height: the company's, or the one the template designer chose for this
    print (another picture, or none; owner, 25 Dec 2026)."""
    choice = print_layout.logo_choice()
    if choice == "none":
        return None
    source = company.logo
    if isinstance(choice, int):
        picture = PrintImage.objects.filter(pk=choice).first()
        source = picture.file if picture else company.logo
    if not source:
        return None
    try:
        with source.open("rb") as handle:
            data = BytesIO(handle.read())
        image = Image(data)
        ratio = image.imageWidth / image.imageHeight
        image.drawHeight, image.drawWidth = height, height * ratio
        return image
    except Exception:  # noqa: BLE001 - a missing or broken logo must not stop the print
        return None


class _Styles:
    """The voucher's text styles at a scale (A5 prints at 0.78; a designer block at its own
    text size divided by 9)."""

    def __init__(self, scale: float):
        def style(name, size, bold=False, **extra):
            return ParagraphStyle(
                name,
                fontName="Helvetica-Bold" if bold else "Helvetica",
                fontSize=size * scale,
                leading=size * scale * 1.25,
                **extra,
            )

        self.scale = scale
        self.body = style("body", 9)
        self.muted = style("muted", 8, textColor=GREY)
        self.head = style("head", 15, bold=True)
        self.title = style("title", 13, bold=True)
        self.right = style("right", 9, alignment=TA_RIGHT)
        self.right_bold = style("right_bold", 9, bold=True, alignment=TA_RIGHT)
        self.bold = style("bold", 9, bold=True)

    def p(self, text, st=None):
        return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), st or self.body)


def letterhead_part(st: _Styles) -> list:
    p, scale = st.p, st.scale
    company = Company.objects.filter(pk=1).first()
    lines = []
    if company:
        lines.append(p(company.name, st.head))
        # The details ticked in the template designer (owner, 25 Dec 2026); by default all
        # but the TIN, as before.
        shows = print_layout.shows
        if company.address and shows("address", True):
            lines.append(p(company.address, st.muted))
        contact = " · ".join(
            value
            for key, value in (
                ("phone", company.phone),
                ("email", company.email),
                ("website", company.website),
            )
            if value and shows(key, True)
        )
        if contact:
            lines.append(p(contact, st.muted))
        numbers = " · ".join(
            x
            for x in (
                f"TIN {company.tin}" if company.tin and shows("tin", False) else "",
                f"Reg. no. {company.registration_no}"
                if company.registration_no and shows("registration_no", True)
                else "",
                f"VAT no. {company.vat_no}" if company.vat_no and shows("vat_no", True) else "",
            )
            if x
        )
        if numbers:
            lines.append(p(numbers, st.muted))
    logo = _logo(company, 16 * mm * scale) if company else None
    return [
        Table(
            [[logo or "", lines]],
            colWidths=[(30 * mm * scale) if logo else 0.1, None],
            style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)],
        )
    ]


def title_part(voucher: Voucher, st: _Styles, width: float) -> list:
    p = st.p
    vt = voucher.voucher_type
    return [
        Table(
            [
                [p("PAYMENT VOUCHER", st.title), p(f"No. {voucher.number}", st.right_bold)],
                [p(vt.name, st.bold), p(f"Date: {voucher.voucher_date:%d/%m/%Y}", st.right)],
                [
                    p(f"Division: {voucher.division.code} {voucher.division.name}"),
                    p(f"Status: {voucher.get_status_display()}", st.right),
                ],
            ],
            colWidths=[width * 0.6, width * 0.4],
            style=[
                ("LINEBELOW", (0, -1), (-1, -1), 0.8, colors.black),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ],
        )
    ]


def payee_part(voucher: Voucher, st: _Styles) -> list:
    p, bold = st.p, st.bold
    rows = []
    if voucher.payee:
        rows.append([p("Pay to", bold), p(f"{voucher.payee.code} {voucher.payee.name}")])
        account = voucher.payee.bank_accounts.filter(is_active=True).order_by("-is_default").first()
        if account:
            bank = ", ".join(x for x in (account.bank_name, account.branch) if x)
            rows.append(
                [
                    p("Bank details", bold),
                    p(f"{bank} · {account.account_name} · A/C {account.account_number}"),
                ]
            )
    elif voucher.transfer_to:
        rows.append(
            [
                p("Transfer to", bold),
                p(f"{voucher.transfer_to.code} {voucher.transfer_to.name}"),
            ]
        )
    if voucher.description:
        rows.append([p("Description", bold), p(voucher.description)])
    if voucher.parent_id:
        rows.append(
            [
                p("Amendment", bold),
                p(
                    f"Revision {voucher.revision} of voucher {voucher.parent.number}"
                    + (f": {voucher.amendment_reason}" if voucher.amendment_reason else "")
                ),
            ]
        )
    if not rows:
        return []
    return [
        Table(
            rows,
            colWidths=[28 * mm * st.scale, None],
            style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")],
        )
    ]


def lines_part(voucher: Voucher, st: _Styles, width: float) -> list:
    p, bold, right, right_bold = st.p, st.bold, st.right, st.right_bold
    header = ["#", "Invoice", "Account", "Division", "Amount", "Tax", "Total"]
    table = [[p(h, bold) if i < 4 else p(h, right_bold) for i, h in enumerate(header)]]
    lines_qs = voucher.lines.select_related("account", "division").prefetch_related(
        "splits__division"
    )
    tax_total = Decimal("0")
    for line in lines_qs:
        invoice = line.invoice_no or "—"
        if line.invoice_date:
            invoice += f"\n{line.invoice_date:%d/%m/%Y}"
        if line.description:
            invoice += f"\n{line.description}"
        account = f"{line.account.number} {line.account.name}" if line.account else ""
        splits = list(line.splits.all())
        division = (
            "\n".join(f"{s.division.code} {_money(s.amount)}" for s in splits)
            if splits
            else (line.division.code if line.division else "")
        )
        tax_total += line.tax_amount
        table.append(
            [
                p(line.line_no),
                p(invoice),
                p(account),
                p(division),
                p(_money(line.amount), right),
                p(_money(line.tax_amount), right),
                p(_money(line.total), right),
            ]
        )
    table.append(
        [
            "",
            p("Total (LKR)", bold),
            "",
            "",
            "",
            p(_money(tax_total), right_bold),
            p(_money(voucher.total_amount), right_bold),
        ]
    )
    widths = [0.05, 0.21, 0.22, 0.16, 0.13, 0.10, 0.13]
    return [
        Table(
            table,
            colWidths=[width * w for w in widths],
            repeatRows=1,
            style=[
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
                ("LINEBELOW", (0, 1), (-1, -2), 0.25, LINE),
                ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ],
        )
    ]


def words_part(voucher: Voucher, st: _Styles) -> list:
    out = [st.p(f"Amount in words: {amount_in_words(voucher.total_amount)}", st.bold)]
    if voucher.wht_total:
        # P2-12: the withholding tax kept and what the payee receives.
        out.append(
            st.p(
                f"Withholding tax kept: LKR {_money(voucher.wht_total)} · Payable to the payee: "
                f"LKR {_money(voucher.total_amount - voucher.wht_total)}",
                st.bold,
            )
        )
    return out


def payment_part(voucher: Voucher, st: _Styles, width: float) -> list:
    """The payments made, or boxes to fill in by hand before payment."""
    p, bold = st.p, st.bold
    story = [p("Payment details", bold)]
    payments = list(
        voucher.payments.filter(cancelled=False)
        .select_related("account")
        .order_by("payment_date", "id")
    )
    if payments:
        rows = [
            [p(h, bold) for h in ("Payment", "Date", "Paid from", "Method", "Reference")]
            + [p("Amount", st.right_bold)]
        ]
        for pay in payments:
            reference = pay.reference
            if pay.cheque_date:
                reference += f" (cheque date {pay.cheque_date:%d/%m/%Y})"
            rows.append(
                [
                    p(pay.number),
                    p(f"{pay.payment_date:%d/%m/%Y}"),
                    p(f"{pay.account.code} {pay.account.name}"),
                    p(pay.get_method_display()),
                    p(reference + (f" · WHT {_money(pay.wht_amount)}" if pay.wht_amount else "")),
                    p(_money(pay.amount), st.right),
                ]
            )
        widths = [0.16, 0.12, 0.26, 0.14, 0.18, 0.14]
        story.append(
            Table(
                rows,
                colWidths=[width * w for w in widths],
                style=[
                    ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ],
            )
        )
        paid = sum((pay.amount for pay in payments), Decimal("0"))
        if paid < voucher.total_amount:
            story.append(p(f"Still to pay: LKR {_money(voucher.total_amount - paid)}", bold))
    else:
        story.append(
            Table(
                [
                    [p("Paid from (bank / cash account)"), p("Cheque no. / transfer reference")],
                    [p("Cheque / payment date"), p("Amount paid")],
                ],
                colWidths=[width / 2, width / 2],
                rowHeights=[9 * mm * st.scale] * 2,
                style=[
                    ("GRID", (0, 0), (-1, -1), 0.4, LINE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TEXTCOLOR", (0, 0), (-1, -1), GREY),
                ],
            )
        )
    return story


def signatures_part(voucher: Voucher, st: _Styles, width: float) -> list:
    p, bold, scale = st.p, st.bold, st.scale
    signed = signatures(voucher)

    def box(label, row):
        who = row.user.full_name if row else ""
        return [
            p(label, bold),
            Spacer(1, 7 * mm * scale),
            p(who),
            p(_when(row.acted_at) if row else "", st.muted),
        ]

    return [
        Table(
            [
                [
                    box("Prepared by", signed["prepared"]),
                    box("Checked by (Accountant)", signed["checked"]),
                    box("Approved by (Director)", signed["approved"]),
                    [
                        p("Received by (payee)", bold),
                        Spacer(1, 7 * mm * scale),
                        p("Name:"),
                        p("Date:", st.muted),
                    ],
                ]
            ],
            colWidths=[width / 4] * 4,
            style=[
                ("BOX", (0, 0), (-1, -1), 0.4, LINE),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ],
        )
    ]


def marks_for(voucher: Voucher, record: VoucherPrint) -> list[str]:
    """What is written across the page so that no copy passes for a voucher to be paid."""
    marks = []
    if voucher.status == Voucher.Status.DELETED:
        marks.append("DELETED")
    elif voucher.status == Voucher.Status.CANCELLED:
        marks.append("CANCELLED")
    elif voucher.status == Voucher.Status.AMENDED:
        marks.append("REPLACED")
    elif voucher.status not in APPROVED:
        marks.append("NOT APPROVED")
    if record.is_copy:
        marks.append("COPY")
    return marks


def printed_line(record: VoucherPrint) -> str:
    printed = f"Printed by {record.printed_by.full_name} on {_when(record.printed_at)}"
    return printed + (" · Copy" if record.is_copy else "")


def render(voucher: Voucher, record: VoucherPrint) -> bytes:
    """The printed voucher. An A4 print uses the layout of the template designer (its
    standard layout until one is saved; TD-09); A5 keeps the standard layout."""
    if record.paper != VoucherPrint.Paper.A5:
        from apps.core import print_templates

        return render_with_layout(voucher, print_templates.layout_for("voucher"), record=record)
    return _standard(voucher, record)


def render_with_layout(
    voucher: Voucher, layout: dict, *, record: VoucherPrint | None = None, compress: bool = True
) -> bytes:
    """The voucher printed from a layout of the template designer (TD-09). The preview has no
    print record: it is marked PREVIEW as well, so it can never pass for a voucher to pay."""
    from apps.core import print_layout

    from . import voucher_layout

    widths = {b["key"]: b["w"] for b in layout["blocks"]}
    marks = marks_for(voucher, record) if record else ["PREVIEW"]
    company = Company.objects.filter(pk=1).first()
    return print_layout.render(
        layout,
        voucher_layout.contents(voucher, widths),
        table="lines",
        mark=" · ".join(marks),
        title=f"Payment voucher {voucher.number}",
        author=company.name if company else "",
        compress=compress,
        footer=printed_line(record) if record else "Preview of a layout, not a voucher",
    )


def _standard(voucher: Voucher, record: VoucherPrint) -> bytes:
    small = record.paper == VoucherPrint.Paper.A5
    page = A5 if small else A4
    scale = 0.78 if small else 1.0
    margin = (10 if small else 15) * mm
    st = _Styles(scale)
    company = Company.objects.filter(pk=1).first()
    width = page[0] - 2 * margin
    gap = 4 * mm * scale

    story = letterhead_part(st) + [Spacer(1, gap)]
    story += title_part(voucher, st, width) + [Spacer(1, 3 * mm * scale)]
    payee = payee_part(voucher, st)
    if payee:
        story += payee + [Spacer(1, 3 * mm * scale)]
    story += lines_part(voucher, st, width) + [Spacer(1, 2 * mm * scale)]
    story += words_part(voucher, st) + [Spacer(1, gap)]
    story += payment_part(voucher, st, width) + [Spacer(1, 5 * mm * scale)]
    story += signatures_part(voucher, st, width)

    marks = marks_for(voucher, record)
    printed = printed_line(record)

    def decorate(canvas, doc):
        canvas.saveState()
        if marks:
            canvas.setFont("Helvetica-Bold", 54 * scale)
            canvas.setFillColor(colors.Color(0.6, 0.6, 0.6, alpha=0.25))
            canvas.translate(page[0] / 2, page[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, " · ".join(marks))
            canvas.rotate(-35)
            canvas.translate(-page[0] / 2, -page[1] / 2)
        canvas.setFont("Helvetica", 7 * scale)
        canvas.setFillColor(GREY)
        canvas.drawString(margin, margin / 2, printed)
        canvas.drawRightString(page[0] - margin, margin / 2, f"Page {doc.page}")
        canvas.restoreState()

    out = BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=page,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=margin,
        title=f"Payment voucher {voucher.number}",
        author=company.name if company else "",
    )
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return out.getvalue()
