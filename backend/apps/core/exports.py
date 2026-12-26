"""Exporting any list or report to Excel or PDF (spec 4.4, backlog P1-08).

A report is a title, a line saying which filters were used, columns and rows. The same rows
give the screen, the Excel sheet and the PDF, so they always agree. Money columns are real
numbers in Excel (with thousands separators) and are totalled at the foot.
"""

import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

FORMATS = ("xlsx", "pdf")
STRONG = "_strong"  # a row key: print the row in bold
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@dataclass(frozen=True)
class Column:
    key: str
    title: str
    kind: str = "text"  # text, money, date, datetime, number
    width: float = 1.0  # relative width in the PDF


def _value(value, kind: str):
    if value in (None, ""):
        return None
    if kind == "money":
        return Decimal(str(value))
    if kind == "number":
        # Testing T32: quantities came out of Excel as text ("300.000"), which cannot be added
        # up. A figure becomes a number; anything else (e.g. "50 kg") stays as written.
        try:
            return Decimal(str(value).replace(",", ""))
        except (ArithmeticError, ValueError):
            return value
    if kind == "datetime" and isinstance(value, datetime):
        return timezone.localtime(value).replace(tzinfo=None)
    return value


def _text(value, kind: str) -> str:
    value = _value(value, kind)
    if value is None:
        return ""
    if kind == "money":
        return f"{value:,.2f}"
    if kind == "number" and isinstance(value, Decimal):
        # As the screen shows it: thousands separated, no trailing zeros (300.000 -> 300).
        text = f"{value:,f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value)


def _totals(columns: list[Column], rows: list[dict]) -> dict:
    return {
        c.key: sum((_value(r.get(c.key), "money") or Decimal("0") for r in rows), Decimal("0"))
        for c in columns
        if c.kind == "money"
    }


def xlsx(
    title: str, subtitle: str, columns: list[Column], rows: list[dict], totals: bool = True
) -> bytes:
    book = Workbook()
    sheet = book.active
    # Excel refuses some characters in a sheet name (e.g. "Open sales orders: deliveries").
    sheet.title = re.sub(r"[\\/*?:\[\]]", "", title)[:31] or "Report"
    sheet.append([title])
    sheet["A1"].font = Font(bold=True, size=13)
    sheet.append([subtitle])
    sheet.append([])
    sheet.append([c.title for c in columns])
    for cell in sheet[4]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append([_value(row.get(c.key), c.kind) for c in columns])
        if row.get(STRONG):
            for cell in sheet[sheet.max_row]:
                cell.font = Font(bold=True)
    sums = _totals(columns, rows) if totals else {}
    if sums and rows:
        foot = [sums.get(c.key, "Total" if i == 0 else None) for i, c in enumerate(columns)]
        sheet.append(foot)
        for cell in sheet[sheet.max_row]:
            cell.font = Font(bold=True)
    for index, column in enumerate(columns, start=1):
        letter = get_column_letter(index)
        formats = {
            "money": "#,##0.00",
            "number": "#,##0.###",
            "date": "dd/mm/yyyy",
            "datetime": "dd/mm/yyyy hh:mm",
        }
        if column.kind in formats:
            for cell in sheet[letter][4:]:
                cell.number_format = formats[column.kind]
        sheet.column_dimensions[letter].width = max(12, min(45, 14 * column.width))
    sheet.freeze_panes = "A5"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def pdf(
    title: str,
    subtitle: str,
    columns: list[Column],
    rows: list[dict],
    printed_by: str,
    totals: bool = True,
):
    page = landscape(A4)
    margin = 12 * mm
    width = page[0] - 2 * margin
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=7.5, leading=9.5)
    bold = ParagraphStyle("bold", parent=body, fontName="Helvetica-Bold")
    right = ParagraphStyle("right", parent=body, alignment=TA_RIGHT)
    right_bold = ParagraphStyle("right_bold", parent=bold, alignment=TA_RIGHT)
    head = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=13, leading=16)
    muted = ParagraphStyle("muted", parent=body, textColor=colors.HexColor("#555555"))

    def cell(text, column, strong=False):
        if column.kind == "money":
            style = right_bold if strong else right
        else:
            style = bold if strong else body
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    data = [[cell(c.title, c, strong=True) for c in columns]]
    for row in rows:
        strong = bool(row.get(STRONG))
        data.append([cell(_text(row.get(c.key), c.kind), c, strong) for c in columns])
    sums = _totals(columns, rows) if totals else {}
    if sums and rows:
        data.append(
            [
                cell(
                    f"{sums[c.key]:,.2f}" if c.key in sums else ("Total" if i == 0 else ""),
                    c,
                    True,
                )
                for i, c in enumerate(columns)
            ]
        )
    whole = sum(c.width for c in columns)
    table = Table(
        data,
        colWidths=[width * c.width / whole for c in columns],
        repeatRows=1,
        hAlign="LEFT",
        style=[
            ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
            ("LINEBELOW", (0, 1), (-1, -1), 0.2, colors.HexColor("#cccccc")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ],
    )
    from .models import Company

    company = Company.objects.filter(pk=1).first()
    story = [
        Paragraph(escape(company.name if company else ""), muted),
        Paragraph(escape(title), head),
        Paragraph(escape(subtitle), muted),
        Spacer(1, 4 * mm),
        table if rows else Paragraph("Nothing to show.", body),
    ]
    stamp = f"Printed by {printed_by} on {timezone.localtime():%d/%m/%Y %H:%M}"

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(margin, margin / 2, stamp)
        canvas.drawRightString(page[0] - margin, margin / 2, f"Page {doc.page}")
        canvas.restoreState()

    out = io.BytesIO()
    SimpleDocTemplate(
        out,
        pagesize=page,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=margin,
        title=title,
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


def response(
    fmt: str, *, title, subtitle, columns, rows, filename, user, totals: bool = True
) -> HttpResponse:
    """The report as a download: fmt is "xlsx" or "pdf". Rows with STRONG set print in bold
    (subtotals); totals=False leaves out the summed foot line (e.g. a balance sheet).
    Refused without the Download reports right (owner, 25 Dec 2026)."""
    from .report_rights import check_download

    check_download(user)
    if fmt == "xlsx":
        content, kind = xlsx(title, subtitle, columns, rows, totals), XLSX
    else:
        content = pdf(title, subtitle, columns, rows, user.full_name, totals)
        kind = "application/pdf"
    reply = HttpResponse(content, content_type=kind)
    reply["Content-Disposition"] = f'attachment; filename="{filename}.{fmt}"'
    return reply


def period_words(start, end) -> str:
    """A report's period in words for its heading (testing T19, 20 Nov 2026: "start to
    today"): "all dates", "from 01/11/2026", "up to 30/11/2026" or "01/11/2026 to 30/11/2026"."""
    if start and end:
        return f"{start:%d/%m/%Y} to {end:%d/%m/%Y}"
    if start:
        return f"from {start:%d/%m/%Y}"
    if end:
        return f"up to {end:%d/%m/%Y}"
    return "all dates"


def wanted(request) -> str | None:
    """The download asked for (?export=xlsx|pdf), or None for the page's own JSON."""
    fmt = (request.query_params.get("export") or "").lower()
    return fmt if fmt in FORMATS else None


def table(fmt, request, *, title, subtitle, spec, rows, filename, totals=False) -> HttpResponse:
    """A download from a column spec of (key, title, kind) tuples (owner, 25 Dec 2026: the
    reports that had none)."""
    columns = [Column(key, name, kind) for key, name, kind in spec]
    return response(
        fmt,
        title=title,
        subtitle=subtitle,
        columns=columns,
        rows=rows,
        filename=filename,
        user=request.user,
        totals=totals,
    )


# --- Reports of several parts (owner, 25 Dec 2026: the company snapshot, customer at a glance) --

_WORDS = {"lkr": "LKR", "pct": "%", "h": "hours", "qty": "quantity", "id": "ID"}
_DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")


def _title(key: str) -> str:
    words = [_WORDS.get(w, w) for w in key.split("_")]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def _scalar(value) -> bool:
    return value is None or isinstance(value, (str, int, float, Decimal, bool, date))


def _kind(values: list) -> str:
    seen = [v for v in values if v not in (None, "")]
    if seen and all(
        isinstance(v, (int, Decimal))
        and not isinstance(v, bool)
        or (isinstance(v, str) and _DECIMAL.match(v))
        for v in seen
    ):
        return "number"
    return "text"


def _show(value):
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return value


def auto_sections(body: dict, heading: str = "") -> list[tuple[str, list[Column], list[dict]]]:
    """A page's reply as tables: its single figures as Item | Figure, each list of records as
    a table of its plain fields (ids left out), nested parts under their own headings."""
    out = []
    figures = []
    for key, value in body.items():
        name = f"{heading}: {_title(key)}" if heading else _title(key)
        if key == "id" or key.endswith("_id"):
            continue
        if _scalar(value):
            figures.append({"item": _title(key), "figure": _show(value)})
        elif isinstance(value, dict):
            out += auto_sections(value, name)
        elif isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            keys = [
                k
                for k in value[0]
                if k != "id" and not k.endswith("_id") and all(_scalar(v.get(k)) for v in value)
            ]
            columns = [Column(k, _title(k), _kind([v.get(k) for v in value])) for k in keys]
            rows = [{k: _show(v.get(k)) for k in keys} for v in value]
            out.append((name, columns, rows))
        elif isinstance(value, list) and value and all(_scalar(v) for v in value):
            figures.append({"item": _title(key), "figure": ", ".join(str(v) for v in value)})
    if figures:
        columns = [Column("item", "Item", "text", 2), Column("figure", "Figure", "text", 1)]
        out.insert(0, (heading or "Summary", columns, figures))
    return out


def sections_response(fmt, request, *, title, subtitle, sections, filename) -> HttpResponse:
    """Several tables as one download: a sheet each in Excel, one after another in the PDF."""
    from .report_rights import check_download

    check_download(request.user)
    if fmt == "xlsx":
        book = Workbook()
        book.remove(book.active)
        used = set()
        for heading, columns, rows in sections:
            name = re.sub(r"[\\/*?:\[\]]", "", heading)[:28] or "Sheet"
            base, n = name, 2
            while name in used:
                name, n = f"{base[:25]} {n}", n + 1
            used.add(name)
            sheet = book.create_sheet(name)
            sheet.append([title])
            sheet["A1"].font = Font(bold=True, size=13)
            sheet.append([f"{subtitle} · {heading}"])
            sheet.append([])
            sheet.append([c.title for c in columns])
            for cell in sheet[4]:
                cell.font = Font(bold=True)
            for row in rows:
                sheet.append([_value(row.get(c.key), c.kind) for c in columns])
            for index, column in enumerate(columns, start=1):
                sheet.column_dimensions[get_column_letter(index)].width = max(
                    12, min(45, 14 * column.width)
                )
        if not sections:
            book.create_sheet("Report").append([title, "Nothing to show."])
        out = io.BytesIO()
        book.save(out)
        reply = HttpResponse(out.getvalue(), content_type=XLSX)
    else:
        parts = [
            pdf(f"{title} · {heading}", subtitle, columns, rows, request.user.full_name, False)
            for heading, columns, rows in sections
        ] or [pdf(title, subtitle, [Column("x", "")], [], request.user.full_name, False)]
        from pypdf import PdfWriter

        writer = PdfWriter()
        for part in parts:
            writer.append(io.BytesIO(part))
        out = io.BytesIO()
        writer.write(out)
        reply = HttpResponse(out.getvalue(), content_type="application/pdf")
    reply["Content-Disposition"] = f'attachment; filename="{filename}.{fmt}"'
    return reply
