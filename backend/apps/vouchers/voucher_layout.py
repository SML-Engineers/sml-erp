"""The payment voucher's blocks for the template designer (TD-09). Each block prints one part
of the voucher with the same code as the standard print (printing.py), at the block's own
text size; the standard layout puts them where the printed voucher has always had them.

The voucher is how money leaves the company, so everything on it stays except the
letterhead: the title with its number, type, date, division and status; the payee and their
bank; the lines with account, division and tax; the amount in words with the withholding
tax; the payment details; and who prepared, checked and approved it, with the payee's
receipt. The marks across the page (NOT APPROVED, COPY, CANCELLED …) and the "Printed by"
line at the foot are always printed. An A5 print keeps the standard layout."""

from reportlab.lib.units import mm

from . import printing
from .models import Voucher

# key, label shown in the designer, may it be hidden?
BLOCKS = [
    ("letterhead", "Letterhead (logo, name, address, numbers)", True),
    ("title", "PAYMENT VOUCHER, number, type, date, division, status", False),
    ("payee", "Pay to, bank details, description", False),
    ("lines", "Invoice lines with account, division and tax", False),
    ("words", "Amount in words and withholding tax", False),
    ("payment", "Payment details", False),
    ("signatures", "Prepared / checked / approved / received by", False),
]

STANDARD = {
    "blocks": [
        {"key": "letterhead", "x": 0, "y": 0, "w": 182, "h": 24, "size": 9, "align": "left"},
        {"key": "title", "x": 0, "y": 26, "w": 182, "h": 24, "size": 9, "align": "left"},
        {"key": "payee", "x": 0, "y": 52, "w": 182, "h": 26, "size": 9, "align": "left"},
        {"key": "lines", "x": 0, "y": 81, "w": 182, "h": 82, "size": 9, "align": "left"},
        {"key": "words", "x": 0, "y": 165, "w": 182, "h": 12, "size": 9, "align": "left"},
        {"key": "payment", "x": 0, "y": 180, "w": 182, "h": 36, "size": 9, "align": "left"},
        {"key": "signatures", "x": 0, "y": 220, "w": 182, "h": 30, "size": 9, "align": "left"},
    ],
    "table_height": "fixed",
}


def contents(voucher: Voucher, widths: dict[str, float]) -> dict:
    """What each block shows for this voucher, at the block's text size (9 = as standard)."""

    def st(size):
        return printing._Styles(float(size) / 9)

    def width(key):
        return widths[key] * mm

    return {
        "letterhead": lambda size, align: printing.letterhead_part(st(size)),
        "title": lambda size, align: printing.title_part(voucher, st(size), width("title")),
        "payee": lambda size, align: printing.payee_part(voucher, st(size)),
        "lines": lambda size, align: printing.lines_part(voucher, st(size), width("lines")),
        "words": lambda size, align: printing.words_part(voucher, st(size)),
        "payment": lambda size, align: printing.payment_part(voucher, st(size), width("payment")),
        "signatures": lambda size, align: printing.signatures_part(
            voucher, st(size), width("signatures")
        ),
    }
