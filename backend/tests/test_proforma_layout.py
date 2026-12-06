"""TD-06: the proforma invoice in the template designer, with the quotation's blocks. Its
required parts stay; it prints from the saved layout with the advance, the bank details and
the packing list on its own page; a draft keeps its mark; the quotation's layout is apart."""

# ruff: noqa: F811  (fixtures shared with test_proformas)
import copy

import pytest

from apps.core import print_templates
from apps.core.models import PrintTemplate
from apps.core.print_templates import TemplateError
from apps.sales import document_layout, proformas

from .test_access import as_user, person
from .test_proformas import (  # noqa: F401
    accountant,
    bank,
    director,
    draft,
    executive,
    lines_of,
    memory_storage,
    rhino,
    text,
    vat_sscl,
    won,
)

pytestmark = pytest.mark.django_db

DOC = "proforma"
URL = f"/api/v1/print-templates/{DOC}/"


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


def standard():
    return copy.deepcopy(document_layout.PROFORMA_STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


def packed(draft, executive, bank):
    proformas.save(
        executive,
        draft,
        lines=lines_of(
            draft, {1: {"cartons": "1", "net_weight_kg": "2", "gross_weight_kg": "2.4"}}
        ),
        bank_account=bank,
        advance_pct="50",
        customer_po="RR/PO/4512",
        port_of_loading="Colombo",
        notes="Moulds stay the property of the customer.\nDelivery from our Seeduwa factory.",
    )
    return draft


def test_the_standard_layout_fits_and_has_every_block():
    assert print_templates.clean(DOC, standard()) == standard()
    assert {b["key"] for b in standard()["blocks"]} == {k for k, _, _ in document_layout.BLOCKS}


@pytest.mark.parametrize("key", ["customer", "title", "refs", "lines", "terms"])
def test_a_required_part_cannot_be_hidden(admin, key):
    layout = standard()
    block(layout, key)["hidden"] = True
    with pytest.raises(TemplateError, match="must stay on the document"):
        print_templates.save(admin, DOC, layout)


def test_the_proforma_prints_from_the_saved_layout_with_its_packing_list(
    admin, draft, executive, bank
):
    packed(draft, executive, bank)
    print_templates.save(admin, DOC, standard())
    assert b"NOT ISSUED" in text(draft)
    proformas.issue(executive, draft)
    pdf = text(draft)
    for expected in (
        b"PROFORMA INVOICE",
        f"Our Ref: {draft.number}".encode(),
        b"Your PO: RR/PO/4512",
        b"Rhino Roofing Products Ltd",
        b"-16,950.00",  # the 3% discount
        b"Advance Payment (50% of the amount before VAT)",
        b"Balance Payment",
        b"Port of Loading",
        b"Bank details for payment",
        b"1000234567",  # the account number, in the bank box at the end of the terms
        b"Delivery from our Seeduwa factory.",  # the notes' last line fits its box
        b"Managing Director",
        b"EXCELLENCE THROUGH EXPERTISE",
        b"PACKING LIST",
        b"2.4",
    ):
        assert expected in pdf, expected
    assert b"NOT ISSUED" not in pdf
    assert pdf.count(b"/Type /Page") - pdf.count(b"/Type /Pages") == 2  # packing on page 2
    assert print_templates.layout_for("quotation") is None


def test_hidden_parts_are_left_out(admin, draft, executive, bank):
    packed(draft, executive, bank)
    layout = standard()
    for key in ("closing", "slogan", "notes"):
        block(layout, key)["hidden"] = True
    print_templates.save(admin, DOC, layout)
    pdf = text(draft)
    for gone in (b"Managing Director", b"EXCELLENCE THROUGH EXPERTISE", b"Seeduwa factory"):
        assert gone not in pdf, gone
    assert b"PACKING LIST" in pdf


def test_the_preview_and_who_may_use_it(admin, draft, executive):
    answer = as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json")
    assert answer["Content-Type"] == "application/pdf"
    assert not PrintTemplate.objects.exists()
    assert as_user(executive).post(
        f"{URL}preview/", {"layout": standard()}, format="json"
    ).status_code in (400, 403)


def test_no_proforma_yet_says_so(admin):
    assert as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json").json() == {
        "detail": "Make a proforma invoice first: the preview prints the latest one."
    }
