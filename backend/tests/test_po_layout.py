"""TD-07: the purchase order in the template designer. The title, supplier, PO number and
terms, delivery, lines, our instructions and the totals stay on it; the letterhead, notes,
closing and signatures may be hidden; the PO prints from the saved layout with its marks."""

# ruff: noqa: F811  (fixtures shared with test_po_printing)
import copy

import pytest

from apps.core import print_templates
from apps.core.models import PrintTemplate
from apps.core.print_templates import TemplateError
from apps.purchasing import order_layout

from .test_access import as_user, person
from .test_po_printing import approved, buyer, director, memory_storage, po, text  # noqa: F401

pytestmark = pytest.mark.django_db

DOC = "purchase_order"
URL = f"/api/v1/print-templates/{DOC}/"
REQUIRED = ["title", "supplier", "facts", "delivery", "lines", "instructions", "totals"]
OPTIONAL = ["letterhead", "notes", "closing", "signatures"]


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


def standard():
    return copy.deepcopy(order_layout.STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


def test_the_standard_layout_has_every_block_and_fits_the_page():
    assert print_templates.clean(DOC, standard()) == standard()
    assert {b["key"] for b in standard()["blocks"]} == {k for k, _, _ in order_layout.BLOCKS}
    assert {k for k, _, may_hide in order_layout.BLOCKS if not may_hide} == set(REQUIRED)


@pytest.mark.parametrize("key", REQUIRED)
def test_a_required_part_cannot_be_hidden(admin, key):
    layout = standard()
    block(layout, key)["hidden"] = True
    with pytest.raises(TemplateError, match="must stay on the document"):
        print_templates.save(admin, DOC, layout)
    assert not PrintTemplate.objects.exists()


def test_the_po_prints_from_the_saved_layout(admin, approved):
    layout = standard()
    block(layout, "signatures")["hidden"] = True
    block(layout, "title")["align"] = "center"
    print_templates.save(admin, DOC, layout)
    pdf = text(approved)
    for words in (
        b"PURCHASE ORDER",
        b"SDD Polymer (Pvt) Ltd",
        b"P.O. No.",
        approved.number.encode(),
        b"Pay Mode",
        b"Net 30",
        b"Delivery Date",
        b"Deliver to:",
        b"48/BL/08",
        b"177,000.00",
        b"VAT Total (18%)",
        b"LKR 31,860.00",
        b"Grand Total",
        b"LKR 208,860.00",
        b"Please indicate our P.O. No",
        b"Payment will be made strictly up to the quantity",
        b"Yours Faithfully",
    ):
        assert words in pdf, words
    assert pdf.index(b"Subtotal") < pdf.index(b"VAT Total (18%)") < pdf.index(b"Grand Total")
    for gone in (b"Managing Director", b"Checked By", b"DRAFT"):
        assert gone not in pdf, gone
    assert print_templates.layout_for("quotation") is None


def test_a_po_not_approved_keeps_its_mark(admin, po):
    print_templates.save(admin, DOC, standard())
    assert b"DRAFT" in text(po)


def test_the_preview_and_who_may_use_it(admin, po, buyer):
    answer = as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json")
    assert answer["Content-Type"] == "application/pdf"
    assert not PrintTemplate.objects.exists()
    assert as_user(buyer).post(
        f"{URL}preview/", {"layout": standard()}, format="json"
    ).status_code in (400, 403)


def test_no_po_yet_says_so(admin):
    assert as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json").json() == {
        "detail": "Make a purchase order first: the preview prints the latest one."
    }
