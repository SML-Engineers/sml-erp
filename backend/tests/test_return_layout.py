"""TD-08: the goods return note in the template designer. Everything stays on it but the
letterhead; it prints from the saved layout with "Our PO" (testing T35) and its mark."""

# ruff: noqa: F811  (fixtures shared with test_purchasing_reports)
import copy

import pytest

from apps.core import print_templates
from apps.core.models import PrintTemplate
from apps.core.print_templates import TemplateError
from apps.purchasing import return_layout, return_printing, returns

from .test_access import as_user
from .test_purchasing_reports import (  # noqa: F401
    memory_storage,
    people,
    po,
    receive_and_accept,
    supplier,
)

pytestmark = pytest.mark.django_db

DOC = "supplier_return"
URL = f"/api/v1/print-templates/{DOC}/"
REQUIRED = ["title", "supplier", "facts", "reason", "lines", "signatures"]


def standard():
    return copy.deepcopy(return_layout.STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


@pytest.fixture
def admin(people):
    from .test_access import person

    return person("admin@sml.lk", "system_admin", all_divisions=True)


@pytest.fixture
def ret(people, supplier):
    line = receive_and_accept(people, po(people, supplier), accepted="95")
    return returns.create(
        people["stores"],
        line.receipt,
        kind="rejected",
        reason="Cracked",
        lines=[returns.LineInput(line.pk, f"{line.receipt.number}-1", "5")],
        vehicle_no="WP LB-4521",
    )


def test_the_standard_layout_has_every_block_and_fits_the_page():
    assert print_templates.clean(DOC, standard()) == standard()
    assert {b["key"] for b in standard()["blocks"]} == {k for k, _, _ in return_layout.BLOCKS}
    assert {k for k, _, may_hide in return_layout.BLOCKS if not may_hide} == set(REQUIRED)


@pytest.mark.parametrize("key", REQUIRED)
def test_a_required_part_cannot_be_hidden(admin, key):
    layout = standard()
    block(layout, key)["hidden"] = True
    with pytest.raises(TemplateError, match="must stay on the document"):
        print_templates.save(admin, DOC, layout)
    assert not PrintTemplate.objects.exists()


def test_the_note_prints_from_the_saved_layout(admin, ret):
    layout = standard()
    block(layout, "letterhead")["hidden"] = True
    print_templates.save(admin, DOC, layout)
    text = return_printing.render(ret, compress=False).replace(b"\\(", b"(").replace(b"\\)", b")")
    for words in (
        b"GOODS RETURN NOTE",
        ret.number.encode(),
        ret.receipt.number.encode(),
        b"Our PO",
        ret.receipt.purchase_order.label.encode(),
        b"WP LB-4521",
        b"Reason: Cracked",
        b"M8-INSERT",
        b"Returned by (Stores)",
        b"Goods taken by (name, NIC)",
        b"Received by the supplier",
        b"NOT YET APPROVED",  # still waiting
    ):
        assert words in text, words
    assert b"Your PO" not in text
    assert print_templates.layout_for("purchase_order") is None


def test_the_preview_and_who_may_use_it(admin, ret, people):
    answer = as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json")
    assert answer["Content-Type"] == "application/pdf"
    assert not PrintTemplate.objects.exists()
    assert as_user(people["stores"]).post(
        f"{URL}preview/", {"layout": standard()}, format="json"
    ).status_code in (400, 403)


def test_no_return_yet_says_so(admin):
    assert as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json").json() == {
        "detail": "Make a goods return note first: the preview prints the latest one."
    }
