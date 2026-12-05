"""QR labels for received packages (backlog P16-07, spec 6A.1): one 100 × 50 mm sticker per
bag, bundle, plate, coil or box, for a thermal label printer (owner, 1 Nov 2026).

The QR code holds the package's lot number. The sticker says QUARANTINE until QC accepts the
lot (P16-08)."""

from io import BytesIO

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from apps.core.models import Company

from .models import GoodsReceipt, ReceiptPackage

WIDTH, HEIGHT = 100 * mm, 50 * mm
QR_SIZE = 40 * mm
TEXT_X = 46 * mm
# Text right of the QR code ends 2 mm before the label's edge (testing T31: long company and
# item names were cut off by a fixed number of characters).
TEXT_WIDTH = WIDTH - TEXT_X - 2 * mm
SMALLEST = 5.0


def _qr(text: str) -> Drawing:
    widget = QrCodeWidget(text, barLevel="M")
    left, bottom, right, top = widget.getBounds()
    drawing = Drawing(
        QR_SIZE,
        QR_SIZE,
        transform=[QR_SIZE / (right - left), 0, 0, QR_SIZE / (top - bottom), 0, 0],
    )
    drawing.add(widget)
    return drawing


def _amount(package: ReceiptPackage, unit: str) -> str:
    if package.net_weight is not None:
        text = f"Net {package.net_weight.normalize():f} kg"
        if unit not in ("kg", "g") and package.quantity is not None:
            text += f" · {package.quantity.normalize():f} {unit}"
        return text
    if package.quantity is not None:
        return f"{package.quantity.normalize():f} {unit}"
    if package.declared_weight is not None:
        return f"Declared {package.declared_weight.normalize():f} kg"
    return ""


def _fit(text: str, limit: int) -> str:
    """A cut by characters, still used by job cards and subcontract notes (wider pages)."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _fits(text: str, font: str, size: float, width: float = TEXT_WIDTH) -> bool:
    return stringWidth(text, font, size) <= width


def _clip(text: str, font: str, size: float, width: float = TEXT_WIDTH) -> str:
    """The last resort: as much of the text as fits, ending in "…"."""
    if _fits(text, font, size, width):
        return text
    while text and not _fits(text + "…", font, size, width):
        text = text[:-1]
    return text.rstrip() + "…"


def _size_for(text: str, font: str, size: float, width: float = TEXT_WIDTH) -> float:
    """The font size, at most `size` and at least SMALLEST, at which the text fits one line."""
    while size > SMALLEST and not _fits(text, font, size, width):
        size = round(size - 0.25, 2)
    return size


def _wrap(text: str, font: str, size: float, max_lines: int = 2, width: float = TEXT_WIDTH):
    """Lines of the text that fit the width, made smaller if needed, never more than max_lines.
    Returns (lines, size); only text too long even at SMALLEST is shortened with "…"."""

    def lines_at(at: float) -> list[str]:
        lines: list[str] = []
        for word in text.split():
            if lines and _fits(f"{lines[-1]} {word}", font, at, width):
                lines[-1] = f"{lines[-1]} {word}"
            else:
                lines.append(word)
        return lines or [""]

    while True:
        lines = lines_at(size)
        if len(lines) <= max_lines and all(_fits(line, font, size, width) for line in lines):
            return lines, size
        if size <= SMALLEST:
            kept = lines[:max_lines]
            kept[-1] = _clip(" ".join([kept[-1], *lines[max_lines:]]), font, size, width)
            return [_clip(line, font, size, width) for line in kept], size
        size = round(size - 0.25, 2)


def draw_fitted(pdf, x: float, y: float, text: str, font: str, size: float) -> None:
    """One line, made smaller until it fits."""
    fitted = _size_for(text, font, size)
    pdf.setFont(font, fitted)
    pdf.drawString(x, y, _clip(text, font, fitted))


def draw_wrapped(pdf, x: float, y: float, text: str, font: str, size: float, step: float) -> float:
    """Up to two lines; returns how far down the text went (for the next line)."""
    lines, fitted = _wrap(text, font, size)
    pdf.setFont(font, fitted)
    for n, line in enumerate(lines):
        pdf.drawString(x, y - n * step, line)
    return (len(lines) - 1) * step


def render(grn: GoodsReceipt, line_no: int | None = None) -> bytes:
    rows = ReceiptPackage.objects.filter(line__receipt=grn).select_related("line__item")
    if line_no is not None:
        rows = rows.filter(line__line_no=line_no)
    company = Company.objects.filter(pk=1).first()
    name = (company.name if company else "").upper()
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(WIDTH, HEIGHT), pageCompression=1)
    pdf.setTitle(f"Labels {grn.number}")
    for package in rows.order_by("line__line_no", "package_no"):
        item = package.line.item
        renderPDF.draw(_qr(package.lot_no), pdf, 3 * mm, 5 * mm)
        x = TEXT_X
        y = HEIGHT - 6 * mm
        draw_fitted(pdf, x, y, name, "Helvetica", 6.5)
        y -= 5 * mm
        draw_fitted(pdf, x, y, package.lot_no, "Helvetica-Bold", 9)
        y -= 5 * mm
        draw_fitted(pdf, x, y, item.code, "Helvetica-Bold", 8)
        y -= 3.8 * mm
        y -= draw_wrapped(pdf, x, y, item.name, "Helvetica", 7, 3 * mm)
        y -= 4.5 * mm
        if package.supplier_lot:
            draw_fitted(pdf, x, y, f"Lot/heat: {package.supplier_lot}", "Helvetica", 7)
            y -= 3.8 * mm
        draw_fitted(pdf, x, y, _amount(package, item.unit), "Helvetica-Bold", 8)
        y -= 3.8 * mm
        draw_fitted(pdf, x, y, f"{grn.number} · {grn.receipt_date:%d-%b-%Y}", "Helvetica", 6.5)
        y -= 3.4 * mm
        draw_fitted(pdf, x, y, grn.supplier.name, "Helvetica", 6.5)
        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawString(x, 3 * mm, "DAMAGED – QUARANTINE" if package.damaged else "QUARANTINE")
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()
