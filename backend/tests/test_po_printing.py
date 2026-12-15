"""Printing and emailing purchase orders (backlog P16-05), in the layout of the owner's
sample PO26061701."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounting import taxes
from apps.accounting.models import TaxCode, TaxComponent
from apps.core import document_email
from apps.core.models import Company
from apps.inventory import items
from apps.masters.models import Currency, Supplier
from apps.purchasing import emails, orders, printing
from apps.purchasing.models import PurchaseOrder
from apps.purchasing.orders import LineInput, PurchasingError

from .test_access import as_user, person
from .test_purchase_orders import im

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()


@pytest.fixture(autouse=True)
def memory_storage(settings):
    """Sent emails keep a copy of the attachment; in tests it stays in memory."""
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


@pytest.fixture
def buyer():
    return person("buyer@sml.lk", "purchasing_officer", all_divisions=True)


@pytest.fixture
def director():
    return person("director@sml.lk", "director", all_divisions=True)


@pytest.fixture
def po(buyer):
    accountant = person("accountant@sml.lk", "accountant", all_divisions=True)
    taxes.add_rate(
        accountant,
        TaxComponent.objects.get(code="VAT"),
        effective_from=TODAY - timedelta(days=400),
        rate="18",
    )
    sdd = Supplier.objects.create(
        code="S0001",
        name="SDD Polymer (Pvt) Ltd",
        address="608-1/1, Dr. Danister De Silva Mawatha,\nColombo 9",
        email="sales@sddpolymer.lk",
        currency=Currency.objects.get(code="LKR"),
        payment_terms_days=30,
    )
    black = items.create_item(
        buyer,
        {
            "code": "48/bl/08",
            "name": "Black MB - 45% Carbon Black - 48/BL/08",
            "category": "raw_material",
            "unit": "kg",
        },
    )
    return orders.create(
        buyer,
        supplier=sdd,
        division=im(),
        lines=[LineInput(black, "300", "590", TaxCode.objects.get(code="VAT"))],
        delivery_date=TODAY + timedelta(days=7),
        leave_vat_off=False,  # these tests print the VAT; the A2 tests below leave it off
    )


@pytest.fixture
def approved(po, buyer, director):
    orders.submit(buyer, po)
    return orders.approve(director, po)


def text(order) -> bytes:
    pdf = printing.render(PurchaseOrder.objects.get(pk=order.pk), compress=False)
    return pdf.replace(b"\\(", b"(").replace(b"\\)", b")")


def test_item_codes_can_have_slashes_like_the_owners(po):
    assert po.lines.get().item.code == "48/BL/08"


def test_the_po_prints_like_the_owners_sample(approved):
    Company.objects.filter(pk=1).update(name="SML Engineers & Manufacturers (Pvt) Ltd")
    pdf = text(approved)
    for words in (
        b"PURCHASE ORDER",
        b"SDD Polymer (Pvt) Ltd",
        b"P.O. No.",
        approved.number.encode(),
        b"Pay Mode",
        b"Online",
        b"Net 30",
        b"Delivery Date",
        b"Deliver to:",
        b"48/BL/08",
        b"Black MB - 45% Carbon Black",
        b"177,000.00",
        b"Grand Total",
        b"LKR 208,860.00",
        b"VAT Total (18%)",
        b"LKR 31,860.00",
        b"Please indicate our P.O. No",
        b"Payment will be made strictly up to the quantity",
        b"Yours Faithfully",
        b"Managing Director",
        b"Checked By",
    ):
        assert words in pdf, words
    assert b"DRAFT" not in pdf


def test_the_totals_run_subtotal_tax_grand_total(approved):
    """Testing T24 (21 Nov 2026): the Grand Total came first, in the lines box, then a
    Subtotal box with the same amount. Now one box: Subtotal, each tax, Grand Total."""
    pdf = text(approved)
    assert pdf.count(b"Grand Total") == 1
    subtotal = pdf.index(b"Subtotal")
    vat = pdf.index(b"VAT Total (18%)")
    grand = pdf.index(b"Grand Total")
    assert subtotal < vat < grand
    assert pdf.index(b"LKR 177,000.00") < pdf.index(b"LKR 31,860.00") < pdf.index(b"LKR 208,860.00")


def test_a_po_without_tax_still_shows_a_tax_line_of_nil(buyer):
    """A PO with no tax code shows "Tax LKR 0.00", so the reader sees no tax was charged."""
    order = orders.create(
        buyer,
        supplier=Supplier.objects.create(
            code="S0002", name="No Tax Ltd", currency=Currency.objects.get(code="LKR")
        ),
        division=im(),
        lines=[
            LineInput(
                items.create_item(
                    buyer,
                    {
                        "code": "BOLT-M8",
                        "name": "Bolt M8",
                        "category": "raw_material",
                        "unit": "pcs",
                    },
                ),
                "10",
                "25",
                None,
            )
        ],
        delivery_date=TODAY + timedelta(days=7),
    )
    pdf = text(order)
    assert pdf.index(b"Subtotal") < pdf.index(b"(Tax)") < pdf.index(b"Grand Total")
    assert pdf.count(b"LKR 0.00") == 1
    assert pdf.count(b"LKR 250.00") == 2  # the subtotal and the grand total


# --- VAT left off the PO (owner, 5 Dec 2026; Accountant's answer A2) ---------------------------


def test_a_po_with_vat_left_off_shows_the_amount_before_vat(po, buyer):
    """The supplier sees the amount before VAT; the PO still carries its
    VAT, for the Director's approval and for matching the invoice."""
    line = po.lines.get()
    po = orders.save(
        buyer, po, lines=[LineInput(line.item, "300", "590", line.tax_code)], leave_vat_off=True
    )
    pdf = text(po)
    assert b"VAT Total" not in pdf and b"(Tax)" not in pdf
    assert b"(excluding VAT)" in pdf
    assert pdf.count(b"LKR 177,000.00") == 2  # the subtotal and the grand total
    assert b"208,860.00" not in pdf
    po.refresh_from_db()
    assert (po.tax_total, po.total_amount) == (Decimal("31860.00"), Decimal("208860.00"))


def test_the_vat_left_off_comes_from_the_form(buyer, po):
    made = orders.create(
        buyer,
        supplier=Supplier.objects.get(code="S0001"),
        division=im(),
        lines=[LineInput(po.lines.get().item, "1", "100", None)],
    )
    assert made.leave_vat_off is False  # retest round 4 (owner): VAT shown unless ticked
    kept = orders.save(
        buyer,
        made,
        lines=[LineInput(po.lines.get().item, "1", "100", None)],
        leave_vat_off=False,
    )
    assert kept.leave_vat_off is False


def test_other_taxes_stay_on_the_po_when_vat_is_left_off(buyer, po):
    """Only the VAT is left off: SSCL stays on the PO the supplier sees."""
    taxes.add_rate(
        person("accountant2@sml.lk", "accountant", all_divisions=True),
        TaxComponent.objects.get(code="SSCL"),
        effective_from=TODAY - timedelta(days=400),
        rate="2.5",
    )
    order = orders.create(
        buyer,
        supplier=Supplier.objects.get(code="S0001"),
        division=im(),
        lines=[LineInput(po.lines.get().item, "1", "100000", TaxCode.objects.get(code="VAT-SSCL"))],
        leave_vat_off=True,
    )
    assert order.total_amount == Decimal("120950.00")  # SSCL 2,500 + VAT 18,450
    pdf = text(order)
    assert b"SSCL Total (2.5%)" in pdf and b"LKR 2,500.00" in pdf
    assert b"VAT Total" not in pdf and b"18,450.00" not in pdf
    assert b"(excluding VAT)" in pdf and b"LKR 102,500.00" in pdf


def test_the_email_gives_the_amount_the_supplier_sees(po):
    po.leave_vat_off = True
    po.save(update_fields=["leave_vat_off"])
    assert emails._values(po)["amount"] == "177,000.00"
    po.leave_vat_off = False
    po.save(update_fields=["leave_vat_off"])
    assert emails._values(po)["amount"] == "208,860.00"


def test_the_api_takes_the_leave_vat_off_choice(po, buyer):
    client = as_user(buyer)
    detail = client.get(f"/api/v1/purchase-orders/{po.pk}/").json()
    assert detail["leave_vat_off"] is False
    line = po.lines.get()
    changed = client.put(
        f"/api/v1/purchase-orders/{po.pk}/",
        {
            "leave_vat_off": True,
            "lines": [
                {
                    "item": line.item_id,
                    "quantity": "300",
                    "unit_price": "590",
                    "tax_code": "VAT",
                }
            ],
        },
        format="json",
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["leave_vat_off"] is True


def test_a_po_not_approved_is_marked_draft(po):
    assert b"NOT APPROVED" in text(po)


def test_only_an_approved_po_is_emailed_by_the_buyer(po, buyer, director):
    document_email.update_account(
        person("admin@sml.lk", "system_admin", all_divisions=True),
        {
            "from_address": "purchasing@smlengineers.lk",
            "host": "smtp.hostinger.com",
            "port": 465,
            "security": "ssl",
            "username": "purchasing@smlengineers.lk",
            "password": "Mailbox-Secret-1",
        },
        reason="go-live",
    )
    with pytest.raises(PurchasingError, match="Only an approved"):
        emails.draft(buyer, po)
    orders.submit(buyer, po)
    approved = orders.approve(director, po)
    with pytest.raises(PurchasingError, match="Purchasing Officer"):
        emails.draft(director, approved)
    message = emails.draft(buyer, approved)
    assert message["to"] == ["sales@sddpolymer.lk"]
    assert approved.number in message["subject"]
    record = emails.send(
        buyer, approved, to=message["to"], subject=message["subject"], body=message["body"]
    )
    assert record.status == "sent"
    (sent,) = mail.outbox
    assert sent.attachments[0][0] == f"PO-{approved.number}.pdf"
    assert sent.attachments[0][1].startswith(b"%PDF")
    assert emails.history(approved)[0]["to"] == "sales@sddpolymer.lk"


def test_the_api_prints_and_emails(approved, buyer):
    client = as_user(buyer)
    pdf = client.get(f"/api/v1/purchase-orders/{approved.pk}/pdf/")
    assert pdf["Content-Type"] == "application/pdf"
    assert f"PO-{approved.number}.pdf" in pdf["Content-Disposition"]
    detail = client.get(f"/api/v1/purchase-orders/{approved.pk}/").json()
    assert detail["can_email"] is True and detail["emails"] == []
    clerk = person("clerk@sml.lk", "clerk", all_divisions=True)
    assert as_user(clerk).get(f"/api/v1/purchase-orders/{approved.pk}/pdf/").status_code == 403
