"""TD-03 (owner, 13 Nov 2026): the tax invoice in the template designer. Its required boxes
(Gazette 2481/22, spec 6.1) stay on the invoice; the optional ones may be hidden; the invoice
prints from the saved layout; the delivery note's layout is not touched."""

# ruff: noqa: F811  (fixtures shared with test_tax_invoices)
import copy

import pytest

from apps.core import print_templates
from apps.core.models import PrintTemplate
from apps.core.print_templates import TemplateError
from apps.sales import invoice_layout, invoice_printing, invoices

from .test_access import as_user, person
from .test_tax_invoices import (  # noqa: F401
    accountant,
    deliver,
    director,
    executive,
    order,
    setup,
    stores,
)

pytestmark = pytest.mark.django_db

DOC = "tax_invoice"
URL = f"/api/v1/print-templates/{DOC}/"
REQUIRED = ["title", "number", "parties", "supply", "lines", "words"]
OPTIONAL = ["letterhead", "notes", "signatures"]


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


def standard():
    return copy.deepcopy(invoice_layout.STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


def issued(accountant, stores, order):
    deliver(stores, order, "50")
    return invoices.issue(accountant, invoices.create(accountant, order))


def test_the_standard_layout_has_every_block_and_fits_the_page():
    assert print_templates.clean(DOC, standard()) == standard()
    keys = {key for key, _, _ in invoice_layout.BLOCKS}
    assert {b["key"] for b in standard()["blocks"]} == keys
    assert {key for key, _, may_hide in invoice_layout.BLOCKS if not may_hide} == set(REQUIRED)


@pytest.mark.parametrize("key", REQUIRED)
def test_a_required_box_cannot_be_hidden(admin, key):
    layout = standard()
    block(layout, key)["hidden"] = True
    with pytest.raises(TemplateError, match="must stay on the document"):
        print_templates.save(admin, DOC, layout)
    assert not PrintTemplate.objects.exists()


def test_a_required_box_cannot_be_left_out(admin):
    layout = standard()
    layout["blocks"] = [b for b in layout["blocks"] if b["key"] != "parties"]
    with pytest.raises(TemplateError, match="must have every block"):
        print_templates.save(admin, DOC, layout)


def test_the_invoice_prints_from_the_saved_layout(admin, accountant, stores, order):
    invoice = issued(accountant, stores, order)
    layout = standard()
    for key in OPTIONAL:
        block(layout, key)["hidden"] = True
    layout["blocks"].append(
        {"key": "text-1", "x": 0, "y": 250, "w": 182, "h": 8, "size": 9, "text": "Thank you"}
    )
    print_templates.save(admin, DOC, layout)
    text = invoice_printing.render(invoice, compress=False)
    for expected in (
        "TAX INVOICE",
        invoice.number,
        "134567890",  # our TIN
        "114455667",  # the customer's TIN
        "Date of supply",
        "Place of supply",
        "DS-114",
        "115,750.00",
        "2.125%",
        "2,459.69",
        "21,277.74",
        "139,487.43",
        "Amount in words",
        "Thank you",
    ):
        assert expected.encode() in text, expected
    for gone in ("Prepared By", "Checked By", "DRAFT", "Exchange rate"):
        assert gone.encode() not in text, gone
    # The delivery note keeps its own (standard) print.
    assert print_templates.layout_for("delivery_note") is None


def test_a_draft_printed_from_a_layout_says_it_is_not_a_tax_invoice(
    admin, accountant, stores, order
):
    deliver(stores, order, "50")
    draft = invoices.create(accountant, order)
    print_templates.save(admin, DOC, standard())
    text = invoice_printing.render(draft, compress=False)
    assert b"DRAFT" in text and b"Tax Invoice No: DRAFT" in text


def test_a_rupee_invoice_has_no_exchange_rate_line(accountant, stores, order):
    """The standard print said "Exchange rate: 1 = LKR 1" on rupee invoices (a variable was
    reused for the unit of the last line); only an export invoice shows it."""
    text = invoice_printing.render(issued(accountant, stores, order), compress=False)
    assert b"Exchange rate" not in text
    assert b"Amount in words" in text


def test_the_preview_prints_the_latest_invoice_with_an_unsaved_layout(
    admin, accountant, stores, order
):
    client = as_user(admin)
    assert client.post(f"{URL}preview/", {"layout": standard()}, format="json").json() == {
        "detail": "Make a tax invoice first: the preview prints the latest one."
    }
    issued(accountant, stores, order)
    answer = client.post(f"{URL}preview/", {"layout": standard()}, format="json")
    assert answer["Content-Type"] == "application/pdf"
    assert not PrintTemplate.objects.exists()  # nothing saved
    assert as_user(accountant).post(
        f"{URL}preview/", {"layout": standard()}, format="json"
    ).status_code in (400, 403)


def test_the_page_lists_the_tax_invoice_with_its_blocks(admin):
    page = as_user(admin).get(URL).json()
    assert page["label"] == "Tax invoice" and page["layout"] == standard()
    hidable = {b["key"]: b["may_hide"] for b in page["blocks"]}
    assert all(not hidable[k] for k in REQUIRED) and all(hidable[k] for k in OPTIONAL)
    documents = as_user(admin).get("/api/v1/print-templates/").json()["documents"]
    assert [d["document"] for d in documents] == [
        "delivery_note",
        DOC,
        "credit_note",
        "quotation",
        "proforma",
    ]
