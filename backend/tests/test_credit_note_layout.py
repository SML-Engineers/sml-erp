"""TD-04: the credit note in the template designer. Like the tax invoice it is a tax document:
its required boxes stay on it; the letterhead and signature lines may be hidden; the note
prints from the saved layout; the other documents' layouts are not touched."""

# ruff: noqa: F811  (fixtures shared with test_credit_notes)
import copy

import pytest

from apps.core import print_templates
from apps.core.models import PrintTemplate
from apps.core.print_templates import TemplateError
from apps.sales import credit_note_layout, credit_note_printing, credit_notes

from .test_access import as_user, person
from .test_credit_notes import (  # noqa: F401
    TODAY,
    accountant,
    director,
    executive,
    invoice,
    price,
    setup,
    stores,
)

pytestmark = pytest.mark.django_db

DOC = "credit_note"
URL = f"/api/v1/print-templates/{DOC}/"
REQUIRED = ["title", "number", "parties", "reason", "lines", "words"]
OPTIONAL = ["letterhead", "signatures"]


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


def standard():
    return copy.deepcopy(credit_note_layout.STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


def test_the_standard_layout_has_every_block_and_fits_the_page():
    assert print_templates.clean(DOC, standard()) == standard()
    assert {b["key"] for b in standard()["blocks"]} == {k for k, _, _ in credit_note_layout.BLOCKS}
    assert {k for k, _, may_hide in credit_note_layout.BLOCKS if not may_hide} == set(REQUIRED)


@pytest.mark.parametrize("key", REQUIRED)
def test_a_required_box_cannot_be_hidden(admin, key):
    layout = standard()
    block(layout, key)["hidden"] = True
    with pytest.raises(TemplateError, match="must stay on the document"):
        print_templates.save(admin, DOC, layout)
    assert not PrintTemplate.objects.exists()


def test_the_note_prints_from_the_saved_layout(admin, invoice, executive, director):
    note = credit_notes.submit(executive, price(executive, invoice, "15750.00"))
    note = credit_notes.approve(director, note)
    layout = standard()
    for key in OPTIONAL:
        block(layout, key)["hidden"] = True
    block(layout, "title")["size"] = 20
    print_templates.save(admin, DOC, layout)
    text = credit_note_printing.render(note, compress=False)
    for expected in (
        "CREDIT NOTE",
        note.number,
        invoice.number,
        "134567890",
        "Price correction",
        "15,750.00",
        "334.69",
        "2,895.24",
        "18,979.93",
        "Amount in words",
        f"{TODAY:%m/%d/%Y}",
    ):
        assert expected.encode() in text, expected
    for gone in ("Prepared By", "Approved By", "DRAFT"):
        assert gone.encode() not in text, gone
    assert print_templates.layout_for("tax_invoice") is None
    assert print_templates.layout_for("delivery_note") is None


def test_a_note_not_yet_approved_carries_the_draft_mark(admin, invoice, executive):
    note = credit_notes.submit(executive, price(executive, invoice, "15750.00"))
    print_templates.save(admin, DOC, standard())
    text = credit_note_printing.render(note, compress=False)
    assert b"DRAFT" in text and b"Credit note No: DRAFT" in text


def test_the_preview_prints_the_latest_note_and_only_for_the_admin_and_director(
    admin, invoice, executive, accountant
):
    client = as_user(admin)
    assert client.post(f"{URL}preview/", {"layout": standard()}, format="json").json() == {
        "detail": "Make a credit note first: the preview prints the latest one."
    }
    credit_notes.submit(executive, price(executive, invoice, "15750.00"))
    answer = client.post(f"{URL}preview/", {"layout": standard()}, format="json")
    assert answer["Content-Type"] == "application/pdf"
    assert not PrintTemplate.objects.exists()  # nothing saved
    assert as_user(accountant).post(
        f"{URL}preview/", {"layout": standard()}, format="json"
    ).status_code in (400, 403)
