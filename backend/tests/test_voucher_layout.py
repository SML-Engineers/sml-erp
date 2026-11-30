"""TD-09: the payment voucher in the template designer. Only the letterhead may be hidden; an
A4 print uses the saved layout with its marks and the "Printed by" line; A5 keeps the
standard layout; the preview is marked PREVIEW so it never passes for a voucher to pay."""

# ruff: noqa: F811  (fixtures shared with test_voucher_row_actions)
import copy

import pytest

from apps.core import print_templates
from apps.core.models import PrintTemplate
from apps.core.print_templates import TemplateError
from apps.vouchers import printing, services, voucher_layout
from apps.vouchers.models import VoucherPrint

from .test_access import as_user
from .test_voucher_row_actions import (  # noqa: F401
    accountant,
    admin,
    at_director,
    clerk,
    director,
    memory_storage,
)

pytestmark = pytest.mark.django_db

DOC = "voucher"
URL = f"/api/v1/print-templates/{DOC}/"
REQUIRED = ["title", "payee", "lines", "words", "payment", "signatures"]


def standard():
    return copy.deepcopy(voucher_layout.STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


def plain(pdf: bytes) -> bytes:
    return pdf.replace(b"\\(", b"(").replace(b"\\)", b")")


def test_the_standard_layout_has_every_block_and_fits_the_page():
    assert print_templates.clean(DOC, standard()) == standard()
    assert {b["key"] for b in standard()["blocks"]} == {k for k, _, _ in voucher_layout.BLOCKS}
    assert {k for k, _, may_hide in voucher_layout.BLOCKS if not may_hide} == set(REQUIRED)


def test_every_standard_box_holds_its_part(clerk, accountant):
    """A part that does not fit its box is left out of the print, so the standard boxes
    must hold what a usual voucher shows, with room to spare."""
    from reportlab.lib.units import mm

    voucher = at_director(clerk, accountant)
    blocks = standard()["blocks"]
    parts = voucher_layout.contents(voucher, {b["key"]: b["w"] for b in blocks})
    for b in blocks:
        needed = sum(f.wrap(b["w"] * mm, 1000 * mm)[1] for f in parts[b["key"]](b["size"], "left"))
        assert needed / mm < b["h"] - 1, b["key"]


@pytest.mark.parametrize("key", REQUIRED)
def test_only_the_letterhead_may_be_hidden(admin, key):
    layout = standard()
    block(layout, key)["hidden"] = True
    with pytest.raises(TemplateError, match="must stay on the document"):
        print_templates.save(admin, DOC, layout)
    assert not PrintTemplate.objects.exists()


def test_an_a4_print_uses_the_saved_layout_with_marks_and_who_printed(
    admin, clerk, accountant, director
):
    voucher = at_director(clerk, accountant)
    layout = standard()
    block(layout, "letterhead")["hidden"] = True
    block(layout, "lines")["size"] = 10
    print_templates.save(admin, DOC, layout)
    used = []
    real = printing.render_with_layout
    printing.render_with_layout = lambda *a, **k: used.append(1) or real(*a, **k)
    try:
        first = as_user(accountant).get(f"/api/v1/vouchers/{voucher.pk}/print/")
        small = as_user(accountant).get(f"/api/v1/vouchers/{voucher.pk}/print/?paper=a5")
    finally:
        printing.render_with_layout = real
    assert first.status_code == 200 and small.status_code == 200
    assert used == [1]  # the A4 print only: A5 keeps the standard layout
    record = VoucherPrint.objects.filter(voucher=voucher).order_by("pk").first()
    pdf = plain(printing.render_with_layout(voucher, layout, record=record, compress=False))
    for words in (
        b"PAYMENT VOUCHER",
        f"No. {voucher.number}".encode(),
        b"Pay to",
        b"I-S0001",
        b"1,000.00",
        b"Amount in words: Rupees One Thousand Only",
        b"Payment details",
        b"Prepared by",
        b"Checked by (Accountant)",
        b"Approved by (Director)",
        b"Received by (payee)",
        clerk.full_name.encode(),
        b"NOT APPROVED",  # still waiting for the Director
        f"Printed by {accountant.full_name}".encode(),
        b"Page 1",
    ):
        assert words in pdf, words
    services.approve(director, voucher)
    voucher.refresh_from_db()
    again = VoucherPrint.objects.filter(voucher=voucher).order_by("pk").last()  # a copy
    pdf = plain(printing.render_with_layout(voucher, layout, record=again, compress=False))
    assert b"COPY" in pdf and b"NOT APPROVED" not in pdf and director.full_name.encode() in pdf


def test_the_preview_is_marked_preview_and_only_for_the_admin_and_director(
    admin, clerk, accountant
):
    assert as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json").json() == {
        "detail": "Make a payment voucher first: the preview prints the latest one."
    }
    voucher = at_director(clerk, accountant)
    answer = as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json")
    assert answer["Content-Type"] == "application/pdf"
    assert not PrintTemplate.objects.exists()
    pdf = plain(printing.render_with_layout(voucher, standard(), compress=False))
    assert b"PREVIEW" in pdf and b"Preview of a layout, not a voucher" in pdf
    assert as_user(accountant).post(
        f"{URL}preview/", {"layout": standard()}, format="json"
    ).status_code in (400, 403)
