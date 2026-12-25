"""Printing a document from a saved layout (owner, 13 Nov 2026: the template designer).

A layout is a list of blocks on an A4 page, each with its place and size in millimetres,
measured from the top-left corner of the printable area (inside the 14 mm margins):

    {"key": "customer", "x": 0, "y": 34, "w": 109, "h": 34, "size": 9, "align": "left"}

One block is the items table. Blocks placed above it print on the first page where they
are put; the table starts where it is put and runs onto as many pages as it needs, with its
heading row repeated; blocks placed below it print after the end of the table, keeping
their distance from it and from each other, on a new page if they no longer fit. A block
keeps to its box; a box too small for what it holds grows downwards rather than leave it
off, and the designer shows each box with what it prints and warns when it is too small.

"table_height": "fixed" keeps the blocks below the table where they were put, as long as
the table ends inside its box on the first page (a pre-printed form's look); "fit", or no
setting (layouts saved before 25 Dec 2026), moves them up to follow the end of the table.

Blocks with a key starting "text-" hold the user's own text (e.g. "Thank you"). A document
module supplies what each of its blocks shows (`contents`).
"""

import base64
import html
import re
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Frame, HRFlowable, Image, Paragraph, Table

MARGIN_MM = 14
PAGE_W_MM = 210 - 2 * MARGIN_MM  # 182
PAGE_H_MM = 297 - 2 * MARGIN_MM  # 269
MARK_COLOUR = colors.Color(0.75, 0.1, 0.1, alpha=0.18)
ALIGN = {"left": TA_LEFT, "center": TA_CENTER, "right": TA_RIGHT}

# What a block's contents function gets: the font size and alignment chosen for the block.
Contents = Callable[[float, str], list]


def text_block(text: str, size: float, align: str) -> list:
    """The user's own text: each line as typed."""
    style = ParagraphStyle(
        "own", fontName="Helvetica", fontSize=size, leading=size * 1.25, alignment=ALIGN[align]
    )
    from xml.sax.saxutils import escape

    return [Paragraph(escape(line) or "&nbsp;", style) for line in text.splitlines() or [""]]


def _frame(x_mm: float, top_mm: float, w_mm: float, h_mm: float) -> Frame:
    """A frame whose top-left corner is (x, top) in printable-area millimetres."""
    bottom = A4[1] - (MARGIN_MM + top_mm + h_mm) * mm
    return Frame(
        (MARGIN_MM + x_mm) * mm,
        bottom,
        w_mm * mm,
        h_mm * mm,
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
        showBoundary=0,
    )


def _fill(frame: Frame, flows: list, canvas) -> None:
    """Put as much as fits into the frame, splitting a table between its rows; what is left
    stays in `flows` for the next page."""
    while flows:
        if frame.add(flows[0], canvas, trySplit=0):
            flows.pop(0)
            continue
        parts = frame.split(flows[0], canvas)
        if len(parts) < 2 or not frame.add(parts[0], canvas, trySplit=0):
            return
        flows[0:1] = parts[1:]


def _flowables(block: dict, contents: dict[str, Contents]) -> list:
    size = float(block.get("size") or 9)
    align = block.get("align") or "left"
    if block["key"].startswith("text-"):
        flows = text_block(block.get("text", ""), size, align)
    else:
        flows = contents[block["key"]](size, align)
    if block.get("font") or block.get("bold") or block.get("colour"):
        flows = restyle(flows, block.get("font"), bool(block.get("bold")), block.get("colour"))
    return flows


# --- Fonts, bold and colour of a block (owner, 25 Dec 2026) ------------------------------
# The PDF's own fonts, so nothing needs embedding: each with its bold.
FONTS = {
    "helvetica": ("Helvetica", "Helvetica-Bold"),
    "times": ("Times-Roman", "Times-Bold"),
    "courier": ("Courier", "Courier-Bold"),
}


def family(font_name: str) -> str:
    name = (font_name or "").lower()
    if name.startswith("times"):
        return "times"
    return "courier" if name.startswith("courier") else "helvetica"


def _is_bold(font_name: str) -> bool:
    return "bold" in (font_name or "").lower()


def _style_of(style: ParagraphStyle, font: str | None, bold: bool, colour) -> ParagraphStyle:
    regular, heavy = FONTS[font or family(style.fontName)]
    return style.clone(
        f"{style.name}-own",
        fontName=heavy if bold or _is_bold(style.fontName) else regular,
        textColor=colors.HexColor(colour) if colour else style.textColor,
    )


def restyle(flows: list, font: str | None, bold: bool, colour: str | None) -> list:
    """The same contents in another font, in bold, or in another colour. Bold is only ever
    added: what the document prints in bold stays bold (e.g. TAX INVOICE)."""
    out = []
    for flow in flows:
        if isinstance(flow, Paragraph):
            out.append(Paragraph(flow.text, _style_of(flow.style, font, bold, colour)))
        elif isinstance(flow, Table):
            rows = flow._cellvalues
            for row in rows:
                for c, value in enumerate(row):
                    if isinstance(value, Paragraph):
                        row[c] = _style_of_paragraph(value, font, bold, colour)
                    elif isinstance(value, list | tuple):
                        row[c] = restyle(list(value), font, bold, colour)
            regular, heavy = FONTS[font or "helvetica"]
            extra = []
            if font or bold:  # words typed straight into cells (e.g. signature lines)
                extra.append(("FONTNAME", (0, 0), (-1, -1), heavy if bold else regular))
            if colour:
                extra.append(("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor(colour)))
            if extra:
                flow.setStyle(extra)
            out.append(flow)
        elif hasattr(flow, "_content"):
            flow._content = restyle(list(flow._content), font, bold, colour)
            out.append(flow)
        else:
            out.append(flow)
    return out


def _style_of_paragraph(p: Paragraph, font, bold, colour) -> Paragraph:
    return Paragraph(p.text, _style_of(p.style, font, bold, colour))


# --- Details of the letterhead and the logo (owner, 25 Dec 2026) -------------------------
# Ticks for single details of the company in the letterhead, as in QuickBooks; a detail with
# no tick in the layout keeps the document's own choice.
DETAILS = {
    "address": "Address",
    "phone": "Telephone",
    "email": "Email",
    "website": "Web site",
    "tin": "TIN",
    "vat_no": "VAT registration no.",
    "registration_no": "Business registration no.",
}
_details: ContextVar[dict | None] = ContextVar("print_layout_details", default=None)
# The logo of this print: None (the company's), "none", or the id of an uploaded picture.
_logo_choice: ContextVar[object] = ContextVar("print_layout_logo", default=None)


def shows(detail: str, default: bool) -> bool:
    """Does the letterhead show this detail of the company?"""
    chosen = (_details.get() or {}).get(detail)
    return default if chosen is None else bool(chosen)


def company_lines(company, para, style, defaults: set[str], skip: tuple = ()) -> list:
    """The company's details under its name, as ticked: the address; telephone, email and web
    site on one line; TIN, VAT and registration numbers on another."""
    lines = []
    if company.address and "address" not in skip and shows("address", "address" in defaults):
        lines.append(para(company.address, style))
    contact = ", ".join(
        f"{label}: {value}"
        for key, label, value in (
            ("phone", "Tel", company.phone),
            ("email", "Email", company.email),
            ("website", "Web", getattr(company, "website", "")),
        )
        if value and key not in skip and shows(key, key in defaults)
    )
    if contact:
        lines.append(para(contact, style))
    numbers = ", ".join(
        f"{label}: {value}"
        for key, label, value in (
            ("tin", "TIN", company.tin),
            ("vat_no", "VAT No", company.vat_no),
            ("registration_no", "Reg. No", company.registration_no),
        )
        if value and key not in skip and shows(key, key in defaults)
    )
    if numbers:
        lines.append(para(numbers, style))
    return lines


def logo_choice():
    return _logo_choice.get()


def render(layout: dict, contents: dict[str, Contents], **options) -> bytes:
    """The document printed from the layout: see _render. The layout's letterhead details
    and logo apply while it prints."""
    details = layout.get("details") or {}
    t1 = _details.set(details if isinstance(details, dict) else {})
    t2 = _logo_choice.set(layout.get("logo"))
    try:
        return _render(layout, contents, **options)
    finally:
        _details.reset(t1)
        _logo_choice.reset(t2)


def _render(
    layout: dict,
    contents: dict[str, Contents],
    *,
    table: str,
    mark: str = "",
    title: str = "",
    author: str = "",
    compress: bool = True,
    extra_pages: list | None = None,
    footer: str = "",
) -> bytes:
    """`extra_pages`: lists of flowables, each starting on a new page after the layout and
    running over whole pages (e.g. the proforma's packing list). `footer`: a small line at
    the foot of every page, with the page number (e.g. who printed a voucher, and "Copy")."""
    capture = _capture.get()
    if capture is not None:
        for block in layout["blocks"]:
            if is_shape(block["key"]):
                continue
            flows = _flowables(block, contents)
            capture[block["key"]] = {
                "items": describe(flows),
                "needed": round(measure(flows, block["w"]), 1),
            }
        return b""
    fixed = layout.get("table_height") == "fixed"
    blocks = [b for b in layout["blocks"] if not b.get("hidden")]
    items = next(b for b in blocks if b["key"] == table)
    before = [b for b in blocks if b is not items and b["y"] < items["y"]]
    # Lines, boxes and pictures first, so text prints over them.
    before.sort(key=lambda b: not is_shape(b["key"]))
    after = sorted(
        (b for b in blocks if b is not items and b["y"] >= items["y"]),
        key=lambda b: (not is_shape(b["key"]), b["y"]),
    )
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=A4, pageCompression=1 if compress else 0)
    canvas.setTitle(title)
    canvas.setAuthor(author)

    page_no = [1]
    pages_started = [1]

    def finish_page():
        if footer:
            canvas.saveState()
            canvas.setFont("Helvetica", 7)
            canvas.setFillColor(colors.HexColor("#555555"))
            canvas.drawString(MARGIN_MM * mm, MARGIN_MM * mm / 2, footer)
            canvas.drawRightString(A4[0] - MARGIN_MM * mm, MARGIN_MM * mm / 2, f"Page {page_no[0]}")
            canvas.restoreState()
            page_no[0] += 1
        if mark:
            canvas.saveState()
            canvas.setFont("Helvetica-Bold", 46)
            canvas.setFillColor(MARK_COLOUR)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(40)
            canvas.drawCentredString(0, 0, mark)
            canvas.restoreState()
        canvas.showPage()
        pages_started[0] += 1

    def place(block: dict, top: float) -> None:
        """A block in its box; a box too small for what it holds grows downwards, so nothing
        is ever left off the print (the designer warns about it)."""
        if is_shape(block["key"]):
            draw_shape(canvas, block, top)
            return
        flows = _flowables(block, contents)
        height = max(block["h"], measure(flows, block["w"]) + 0.5)
        height = min(height, PAGE_H_MM - top)
        _frame(block["x"], top, block["w"], height).addFromList(flows, canvas)

    for block in before:
        place(block, block["y"])

    # The items table: from its place on the first page, then whole pages as needed.
    rows = _flowables(items, contents)
    frame = _frame(items["x"], items["y"], items["w"], PAGE_H_MM - items["y"])
    _fill(frame, rows, canvas)
    while rows:
        finish_page()
        frame = _frame(items["x"], 0, items["w"], PAGE_H_MM)
        stuck = rows[0]
        _fill(frame, rows, canvas)
        if rows and rows[0] is stuck:  # nothing went onto a whole page: leave it out
            rows.pop(0)
    page_no_at_table_end = [pages_started[0]]
    # Where the table ended, in printable-area millimetres from the top.
    end = PAGE_H_MM - (frame._y / mm - MARGIN_MM)

    if after:
        design_end = items["y"] + items["h"]
        first = min(b["y"] for b in after)
        gap = max(first - design_end, 0)
        span = max(b["y"] + b["h"] for b in after) - first
        top = end + gap
        if fixed and page_no_at_table_end[0] == 1 and end <= design_end:
            top = first  # a fixed-height table: what is below it stays where it was put
        if top + span > PAGE_H_MM:  # they keep together on a new page
            finish_page()
            top = 0
        for block in after:
            place(block, top + block["y"] - first)
    for flows in extra_pages or []:
        flows = list(flows)
        while flows:
            finish_page()
            stuck = flows[0]
            _fill(_frame(0, 0, PAGE_W_MM, PAGE_H_MM), flows, canvas)
            if flows and flows[0] is stuck:  # too big for a whole page: leave it out
                flows.pop(0)
    finish_page()
    canvas.save()
    return buffer.getvalue()


# The designer shows each block with what it prints (owner, 25 Dec 2026: "the printed
# invoice doesn't match the layout designer"). Inside `capturing()`, render() does not draw:
# it describes each block's contents for the browser, and how tall they need to be.
_capture: ContextVar[dict | None] = ContextVar("print_layout_capture", default=None)

_BIG = 10_000 * mm


@contextmanager
def capturing():
    found: dict = {}
    token = _capture.set(found)
    try:
        yield found
    finally:
        _capture.reset(token)


def _mm(points) -> float:
    return round(float(points) / mm, 2)


def measure(flows: list, w_mm: float) -> float:
    """How tall the flowables are, in mm, at this width."""
    total = 0.0
    for flow in flows:
        try:
            _, h = flow.wrap(w_mm * mm, _BIG)
        except Exception:  # noqa: BLE001 - a flowable that cannot say is counted as nothing
            h = 0
        total += h + flow.getSpaceBefore() + flow.getSpaceAfter()
    return total / mm


def _colour(value) -> str | None:
    if value is None:
        return None
    try:
        return colors.toColor(value).hexval().replace("0x", "#")
    except Exception:  # noqa: BLE001
        return None


def _paragraph(p: Paragraph) -> dict:
    style = p.style
    raw = re.sub(r"<br\s*/?>", "\n", p.text or "", flags=re.I)
    bold = "Bold" in (style.fontName or "") or bool(re.search(r"<b>|<strong>", raw, re.I))
    text = html.unescape(re.sub(r"<[^>]+>", "", raw)).replace("\xa0", " ")
    return {
        "t": "p",
        "text": text,
        "size": float(style.fontSize),
        "leading": float(style.leading or style.fontSize * 1.2),
        "bold": bold,
        "font": family(style.fontName),
        "align": {TA_CENTER: "center", TA_RIGHT: "right"}.get(style.alignment, "left"),
        "colour": _colour(style.textColor),
        "before": _mm(p.getSpaceBefore()),
        "after": _mm(p.getSpaceAfter()),
    }


def _image(image: Image) -> dict:
    """The picture as a PNG data address (the logo is small)."""
    src = ""
    try:
        reader = getattr(image, "_img", None)
        picture = getattr(reader, "_image", None)
        if picture is None:
            from PIL import Image as Picture

            picture = Picture.open(image.filename)
        out = BytesIO()
        picture.save(out, format="PNG")
        src = f"data:image/png;base64,{base64.b64encode(out.getvalue()).decode()}"
    except Exception:  # noqa: BLE001 - a picture that cannot be read is drawn as an empty box
        src = ""
    return {"t": "image", "src": src, "w": _mm(image.drawWidth), "h": _mm(image.drawHeight)}


def _cell(value) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, str | int | float):
        return [
            {
                "t": "p",
                "text": str(value),
                "size": 9,
                "leading": 11,
                "bold": False,
                "align": "left",
                "colour": None,
                "before": 0,
                "after": 0,
            }
        ]
    if isinstance(value, list | tuple):
        return describe(list(value))
    return describe([value])


def _index(i: int, n: int) -> int:
    return i + n if i < 0 else i


def _table(table: Table) -> dict:
    rows = table._cellvalues
    n_rows = len(rows)
    n_cols = max((len(r) for r in rows), default=0)
    widths = list(table._colWidths or [None] * n_cols)
    known = [w for w in widths if isinstance(w, int | float)]
    total = table._width if getattr(table, "_width", 0) else sum(known)
    cols = [_mm(w) if isinstance(w, int | float) else None for w in widths]
    cells = [
        [
            {"items": _cell(rows[r][c] if c < len(rows[r]) else ""), "b": [0, 0, 0, 0]}
            for c in range(n_cols)
        ]
        for r in range(n_rows)
    ]

    def each(sc, ec):
        c0, r0 = _index(sc[0], n_cols), _index(sc[1], n_rows)
        c1, r1 = _index(ec[0], n_cols), _index(ec[1], n_rows)
        for r in range(max(r0, 0), min(r1, n_rows - 1) + 1):
            for c in range(max(c0, 0), min(c1, n_cols - 1) + 1):
                yield r, c, r0, r1, c0, c1

    for cmd in getattr(table, "_linecmds", []):
        op, sc, ec, weight = cmd[0], cmd[1], cmd[2], cmd[3]
        width = round(float(weight or 0), 2)
        for r, c, r0, r1, c0, c1 in each(sc, ec):
            b = cells[r][c]["b"]  # top, right, bottom, left in points
            if op in ("GRID", "BOX", "OUTLINE"):
                if op == "GRID" or r == r0:
                    b[0] = max(b[0], width)
                if op == "GRID" or r == r1:
                    b[2] = max(b[2], width)
                if op == "GRID" or c == c0:
                    b[3] = max(b[3], width)
                if op == "GRID" or c == c1:
                    b[1] = max(b[1], width)
            elif op == "INNERGRID":
                if r > r0:
                    b[0] = max(b[0], width)
                if c > c0:
                    b[3] = max(b[3], width)
            elif op == "LINEABOVE":
                b[0] = max(b[0], width)
            elif op == "LINEBELOW":
                b[2] = max(b[2], width)
            elif op == "LINEBEFORE":
                b[3] = max(b[3], width)
            elif op == "LINEAFTER":
                b[1] = max(b[1], width)
    for cmd in getattr(table, "_bkgrndcmds", []):
        if cmd[0] == "BACKGROUND":
            for r, c, *_ in each(cmd[1], cmd[2]):
                cells[r][c]["bg"] = _colour(cmd[3])
    for cmd in getattr(table, "_spanCmds", []):
        c0, r0 = _index(cmd[1][0], n_cols), _index(cmd[1][1], n_rows)
        c1, r1 = _index(cmd[2][0], n_cols), _index(cmd[2][1], n_rows)
        if not (0 <= r0 < n_rows and 0 <= c0 < n_cols):
            continue
        cells[r0][c0]["span"] = [c1 - c0 + 1, r1 - r0 + 1]
        for r in range(r0, min(r1, n_rows - 1) + 1):
            for c in range(c0, min(c1, n_cols - 1) + 1):
                if (r, c) != (r0, c0):
                    cells[r][c]["skip"] = True
    return {"t": "table", "cols": cols, "width": _mm(total), "rows": cells}


def describe(flows: list) -> list:
    """The flowables as plain data the designer page draws: paragraphs, tables (with their
    ruled lines, shading and joined cells), images and spaces, in mm and points."""
    out = []
    for flow in flows:
        if isinstance(flow, Paragraph):
            out.append(_paragraph(flow))
        elif isinstance(flow, Table):
            out.append(_table(flow))
        elif isinstance(flow, Image):
            out.append(_image(flow))
        elif isinstance(flow, HRFlowable):
            out.append({"t": "rule"})
        elif hasattr(flow, "_content"):  # KeepTogether and the like
            out.extend(describe(list(flow._content)))
        else:
            try:
                _, h = flow.wrap(PAGE_W_MM * mm, _BIG)
            except Exception:  # noqa: BLE001
                h = 0
            out.append({"t": "space", "h": _mm(h)})
    return out


# --- Lines, boxes and pictures (owner, 25 Dec 2026, as in QuickBooks' Layout Designer) ----
SHAPES = ("line-", "box-", "pic-")


def is_shape(key: str) -> bool:
    return key.startswith(SHAPES)


def draw_shape(canvas, block: dict, top: float) -> None:
    """A line along the longer side of its box (through its middle), a box with an optional
    light fill, or a picture fitted inside its box."""
    x = (MARGIN_MM + block["x"]) * mm
    y_top = A4[1] - (MARGIN_MM + top) * mm
    w, h = block["w"] * mm, block["h"] * mm
    colour = colors.HexColor(block.get("colour") or "#000000")
    canvas.saveState()
    canvas.setStrokeColor(colour)
    canvas.setLineWidth(float(block.get("weight") or 0.75))
    kind = block["key"].split("-", 1)[0]
    if kind == "line":
        if w >= h:
            canvas.line(x, y_top - h / 2, x + w, y_top - h / 2)
        else:
            canvas.line(x + w / 2, y_top, x + w / 2, y_top - h)
    elif kind == "box":
        fill = block.get("fill")
        if fill:
            canvas.setFillColor(colors.HexColor(fill))
        canvas.rect(
            x, y_top - h, w, h, stroke=1 if block.get("weight", 0.75) else 0, fill=1 if fill else 0
        )
    elif kind == "pic":
        reader = _picture(block.get("image"))
        if reader is not None:
            canvas.drawImage(
                reader, x, y_top - h, w, h, preserveAspectRatio=True, anchor="c", mask="auto"
            )
    canvas.restoreState()


def _picture(image_id):
    from reportlab.lib.utils import ImageReader

    from .models import PrintImage

    picture = PrintImage.objects.filter(pk=image_id).first() if image_id else None
    if picture is None:
        return None
    try:
        with picture.file.open("rb") as handle:
            return ImageReader(BytesIO(handle.read()))
    except Exception:  # noqa: BLE001 - a missing picture must not stop the print
        return None
