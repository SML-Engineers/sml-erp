"""QR labels for moulds (backlog P3-01): one 100 x 50 mm sticker per mould, for the same
thermal label printer as the goods-receipt labels. The QR code holds the mould's code, which
the supervisors scan on the shift report (P3-08)."""

from io import BytesIO

from reportlab.graphics import renderPDF
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from apps.core.models import Company
from apps.inventory.labels import HEIGHT, TEXT_X, WIDTH, _qr, draw_fitted, draw_wrapped


def render(moulds) -> bytes:
    company = Company.objects.filter(pk=1).first()
    name = (company.name if company else "").upper()
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(WIDTH, HEIGHT), pageCompression=1)
    pdf.setTitle("Mould labels")
    for mould in moulds:
        renderPDF.draw(_qr(mould.code), pdf, 3 * mm, 5 * mm)
        x, y = TEXT_X, HEIGHT - 6 * mm
        draw_fitted(pdf, x, y, name, "Helvetica", 6.5)
        y -= 6 * mm
        draw_fitted(pdf, x, y, mould.code, "Helvetica-Bold", 12)
        y -= 5 * mm
        y -= draw_wrapped(pdf, x, y, mould.name, "Helvetica", 7.5, 3.2 * mm)
        y -= 4.5 * mm
        for part in mould.parts.select_related("item")[:3]:
            draw_fitted(pdf, x, y, f"{part.item.code} x {part.cavities}", "Helvetica", 7.5)
            y -= 3.8 * mm
        if mould.owner == mould.Owner.CUSTOMER and mould.customer_id:
            draw_fitted(pdf, x, y, f"Owner: {mould.customer.name}", "Helvetica", 7.5)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()
