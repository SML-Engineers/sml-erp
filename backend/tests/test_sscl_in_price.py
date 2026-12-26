"""SSCL inside the unit price for some customers (owner, 25 Dec 2026; sales/pricing.py).

The owner's case: 40 pieces at 1,069.68 with SSCL 2.125% and VAT 18%. Shown with SSCL apart
it is 42,787.20 + SSCL 909.23 = 43,696.43, VAT 7,865.36, total 51,561.79. With SSCL inside the
price (1,092.41, the price typed on the quotation) the customer reads 40 × 1,092.41 =
43,696.40, VAT 7,865.35, total 51,561.75, and the books record a sale of 42,787.17 and SSCL
of 909.23 (2.125% of 42,787.17)."""

import random
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest
from django.utils import timezone

from apps.accounting import taxes
from apps.accounting.models import Account, TaxCode, TaxComponent
from apps.core.models import Company, Division
from apps.masters import customers
from apps.sales import (
    deliveries,
    invoice_printing,
    invoices,
    orders,
    pricing,
    printing,
    proforma_printing,
    proformas,
    services,
    workflow,
)
from apps.sales.deliveries import LineInput as DeliveryLine
from apps.sales.orders import Delivery
from apps.sales.orders import LineInput as OrderLine
from apps.sales.services import BreakInput
from apps.sales.services import LineInput as QuoteLine

from .test_access import as_user, person

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
D = Decimal
GO_LIVE = date(2024, 1, 1)


@pytest.fixture
def accountant():
    return person("accountant@sml.lk", "accountant", all_divisions=True)


@pytest.fixture
def executive():
    return person("sales@sml.lk", "sales_executive", all_divisions=True)


@pytest.fixture
def director():
    return person("director@sml.lk", "director", all_divisions=True)


@pytest.fixture
def stores():
    return person("stores@sml.lk", "store_supervisor", all_divisions=True)


@pytest.fixture(autouse=True)
def setup(accountant, settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    for code, rate in (("SSCL", "2.125"), ("VAT", "18")):
        component = TaxComponent.objects.get(code=code)
        taxes.add_rate(accountant, component, effective_from=GO_LIVE, rate=rate)
    Company.objects.filter(pk=1).update(name="SML Engineers (Pvt) Ltd", tin="134567890")
    Division.objects.filter(code="WS").update(tax_invoice_code="W1")


@pytest.fixture
def code():
    return TaxCode.objects.get(code="VAT-SSCL")


@pytest.fixture
def customer(executive):
    return customers.create_customer(
        executive,
        {"name": "Lanka Tiles PLC", "billing_address": "Nugegoda", "sscl_in_price": True},
        confirmed=True,
    )


def quote(executive, customer, code, price="1092.41", **values):
    return services.save(
        executive,
        None,
        customer=customer,
        division=Division.objects.get(code="WS"),
        lines=[
            QuoteLine(
                description="Drive shaft, EN8",
                quantity="40",
                unit_price=price,
                tax_code=code,
                breaks=[BreakInput("100", "1021.25")],
            )
        ],
        **values,
    )


def won(executive, director, q):
    workflow.submit(executive, q)
    workflow.approve(director, q)
    workflow.mark_sent(executive, q)
    return workflow.record_outcome(executive, q, accepted=True, reason="price")


def confirmed_order(executive, director, customer, code):
    q = won(executive, director, quote(executive, customer, code))
    o = orders.from_quotation(executive, q)
    orders.save(
        executive,
        o,
        customer_po="LT/PO/1201",
        lines=[
            OrderLine(
                quantity=line.quantity,
                quotation_line=line.quotation_line,
                schedule=[Delivery(TODAY, line.quantity)],
            )
            for line in o.lines.order_by("line_no")
        ],
    )
    return orders.confirm(executive, o)


def deliver(stores, order, quantity):
    line = order.lines.get()
    return deliveries.issue(
        stores, deliveries.create(stores, order, lines=[DeliveryLine(line, quantity)])
    )


# --- Working out a line ---------------------------------------------------------------------


def test_the_owners_line_adds_up_and_ssc_l_stays_the_rate_of_the_sale(code):
    plain = pricing.price(code, D("40"), D("1069.68"), 0, TODAY)
    assert (plain.net, plain.taxes.lines[0].amount, plain.tax) == (
        D("42787.20"),
        D("909.23"),
        D("909.23") + D("7865.36"),
    )
    inside = pricing.price(code, D("40"), D("1092.41"), 0, TODAY, inside=True)
    assert (inside.shown_unit_price, inside.shown_amount, inside.shown_net) == (
        D("1092.41"),
        D("43696.40"),
        D("43696.40"),
    )
    sscl, vat = inside.taxes.lines
    assert (inside.net, sscl.amount, vat.amount) == (D("42787.17"), D("909.23"), D("7865.35"))
    assert inside.net + sscl.amount == inside.shown_net
    assert inside.net + inside.tax == D("51561.75")


def test_a_discount_comes_off_the_customers_figures(code):
    p = pricing.price(code, D("40"), D("1092.41"), D("5"), TODAY, inside=True)
    assert (p.shown_amount, p.shown_discount, p.shown_net) == (
        D("43696.40"),
        D("2184.82"),
        D("41511.58"),
    )
    sscl, vat = p.taxes.lines
    assert p.net + sscl.amount == p.shown_net
    assert vat.amount == (p.shown_net * D("0.18")).quantize(D("0.01"), ROUND_HALF_UP)
    assert p.amount - p.discount == p.net


def test_every_line_adds_up_and_ssc_l_is_off_the_rate_by_a_cent_at_most(code):
    rng = random.Random(25122026)  # noqa: S311 (test figures, not secrets)
    for _ in range(400):
        qty = D(rng.choice(["1", "3", "7", "40", "125", "1000", "2.5", "10000"]))
        unit = D(rng.randint(1, 500_000)) / 100
        pct = rng.choice([D("0"), D("2.5"), D("10")])
        p = pricing.price(code, qty, unit, pct, TODAY, inside=True)
        sscl, vat = p.taxes.lines
        assert p.net + sscl.amount == p.shown_net, (qty, unit, pct)
        exact = (p.net * D("0.02125")).quantize(D("0.01"), ROUND_HALF_UP)
        assert abs(sscl.amount - exact) <= D("0.01"), (qty, unit, pct)
        assert vat.amount == (p.shown_net * D("0.18")).quantize(D("0.01"), ROUND_HALF_UP)


def test_a_line_without_sscl_is_worked_out_as_before(code):
    exempt = TaxCode.objects.filter(lines__isnull=True).first() or None
    p = pricing.price(exempt, D("40"), D("1069.68"), 0, TODAY, inside=True)
    assert (p.shown_unit_price, p.amount, p.inside) == (D("1069.68"), D("42787.20"), False)


# --- Customer and quotation ------------------------------------------------------------------


def test_the_customer_s_setting_goes_on_each_new_quotation_and_can_be_changed(
    executive, customer, code
):
    q = quote(executive, customer, code)
    assert q.sscl_in_price is True
    assert (q.subtotal, q.tax_total, q.total_amount) == (
        D("42787.17"),
        D("909.23") + D("7865.35"),
        D("51561.75"),
    )
    q = services.save(
        executive,
        q,
        lines=[
            QuoteLine(
                description="Drive shaft, EN8", quantity="40", unit_price="1069.68", tax_code=code
            )
        ],
        sscl_in_price=False,
    )
    assert (q.sscl_in_price, q.subtotal, q.total_amount) == (False, D("42787.20"), D("51561.79"))
    other = customers.create_customer(executive, {"name": "Hayleys"}, confirmed=True)
    assert quote(executive, other, code, "1069.68").sscl_in_price is False


def test_the_printed_quotation_shows_ssc_l_inside_and_vat_alone(executive, customer, code):
    q = quote(executive, customer, code)
    text = printing.render(q, compress=False)
    for expected in (b"1,092.41", b"43,696.40", b"7,865.35", b"51,561.75", b"1,021.25 each"):
        assert expected in text, expected
    for hidden in (b"SSCL", b"909.23", b"1,069.68", b"42,787"):
        assert hidden not in text, hidden


def test_a_customer_without_the_setting_still_sees_ssc_l(executive, code):
    other = customers.create_customer(executive, {"name": "Hayleys"}, confirmed=True)
    text = printing.render(quote(executive, other, code, "1069.68"), compress=False)
    for expected in (b"SSCL", b"909.23", b"1,069.68", b"43,696.43", b"51,561.79"):
        assert expected in text, expected


def test_the_quotation_screen_keeps_ssc_l_and_says_what_the_customer_sees(
    executive, customer, code
):
    q = quote(executive, customer, code)
    body = as_user(executive).get(f"/api/v1/quotations/{q.pk}/").json()
    assert body["sscl_in_price"] is True
    assert body["customer_prices"] == {"1": "1092.41"}
    assert [(t["name"], t["amount"]) for t in body["taxes"]] == [
        ("SSCL", "909.23"),
        ("VAT", "7865.35"),
    ]
    assert body["before_vat"] == "43696.40"


def test_the_customer_api_sets_it(executive):
    client = as_user(executive)
    made = client.post(
        "/api/v1/customers/", {"name": "Abans", "sscl_in_price": True}, format="json"
    ).json()
    assert made["sscl_in_price"] is True
    changed = client.patch(
        f"/api/v1/customers/{made['id']}/", {"sscl_in_price": False}, format="json"
    ).json()
    assert changed["sscl_in_price"] is False


# --- Proforma, order, invoice ------------------------------------------------------------------


def test_the_proforma_carries_it_and_the_advance_is_on_the_customers_amount(
    executive, director, customer, code
):
    q = won(executive, director, quote(executive, customer, code))
    p = proformas.create(executive, q)
    p = proformas.save(
        executive,
        p,
        lines=[proformas.LineInput(line.quotation_line, line.quantity) for line in p.lines.all()],
        advance_pct="50",
    )
    assert p.sscl_in_price is True
    assert (p.total_amount, p.vat_amount, p.advance_amount) == (
        D("51561.75"),
        D("7865.35"),
        D("21848.20"),
    )
    text = proforma_printing.render(p, compress=False)
    for expected in (b"1,092.41", b"43,696.40", b"7,865.35", b"51,561.75", b"21,848.20"):
        assert expected in text, expected
    assert b"SSCL" not in text


def test_the_order_and_invoice_agree_with_the_quotation_and_the_books_keep_ssc_l(
    executive, director, stores, accountant, customer, code
):
    order = confirmed_order(executive, director, customer, code)
    assert (order.sscl_in_price, order.total_amount) == (True, D("51561.75"))

    deliver(stores, order, "10")
    first = invoices.issue(accountant, invoices.create(executive, order))
    deliver(stores, order, "30")
    second = invoices.issue(accountant, invoices.create(executive, order))
    # 10 × 1,092.41 = 10,924.10 and 30 × 1,092.41 = 32,772.30, each with its VAT.
    assert [(i.sscl_in_price, i.total_amount) for i in (first, second)] == [
        (True, D("10924.10") + D("1966.34")),
        (True, D("32772.30") + D("5899.01")),
    ]
    for invoice, shown in ((first, D("10924.10")), (second, D("32772.30"))):
        line = invoice.lines.get()
        sscl = invoice.taxes.get(label="SSCL").amount
        assert line.net + sscl == shown
        assert sscl == (line.net * D("0.02125")).quantize(D("0.01"), ROUND_HALF_UP)
        entry = {x.account.number: (x.debit, x.credit) for x in invoice.journal_entry.lines.all()}
        assert entry["4010"] == (0, line.net)
        assert entry["2110"] == (0, sscl)
        assert entry["1100"] == (invoice.total_amount, 0)

    text = invoice_printing.render(second, compress=False)
    for expected in (b"1,092.41", b"32,772.30", b"5,899.01", b"38,671.31"):
        assert expected in text, expected
    assert b"SSCL" not in text
    body = as_user(accountant).get(f"/api/v1/tax-invoices/{second.pk}/").json()
    assert body["sscl_in_price"] is True
    assert body["lines"][0]["customer_rate"] == "1092.41"
    assert [t["label"] for t in body["taxes"]] == ["SSCL", "VAT"]
    # Round 10: the screen showed 1,092.41 beside the amount without SSCL. It now also has the
    # amount as printed, and says which tax is inside the price.
    assert body["lines"][0]["customer_amount"] == "32772.30"
    assert body["lines"][0]["customer_discount"] == "0.00"
    assert [t["inside_price"] for t in body["taxes"]] == [True, False]
    assert Account.objects.get(number="2110")


def test_a_repeat_order_typed_in_takes_the_customer_s_setting(executive, customer, code):
    o = orders.direct(
        executive,
        customer=customer,
        division=Division.objects.get(code="WS"),
        lines=[
            OrderLine(
                quantity="40",
                description="Drive shaft, EN8",
                unit_price="1092.41",
                tax_code=code,
                schedule=[Delivery(TODAY, "40")],
            )
        ],
    )
    assert (o.sscl_in_price, o.total_amount) == (True, D("51561.75"))
    o = orders.save(
        executive,
        o,
        sscl_in_price=False,
        lines=[
            OrderLine(
                quantity="40",
                description="Drive shaft, EN8",
                unit_price="1069.68",
                tax_code=code,
                schedule=[Delivery(TODAY, "40")],
            )
        ],
    )
    assert (o.sscl_in_price, o.total_amount) == (False, D("51561.79"))


def test_the_credit_note_shows_ssc_l_inside_too_and_the_books_keep_it_apart(
    executive, director, stores, accountant, customer, code
):
    from apps.sales import credit_note_printing, credit_notes

    order = confirmed_order(executive, director, customer, code)
    deliver(stores, order, "40")
    invoice = invoices.issue(accountant, invoices.create(executive, order))
    line = invoice.lines.get()
    # The whole line back: its net 42,787.17, SSCL 909.23, VAT 7,865.35.
    note = credit_notes.create(
        executive,
        invoice,
        lines=[credit_notes.LineInput(line, line.net, "40")],
        kind="return",
        reason="Wrong material",
    )
    assert [(t.label, t.amount) for t in note.taxes.all()] == [
        ("SSCL", D("909.23")),
        ("VAT", D("7865.35")),
    ]
    assert note.total_amount == invoice.total_amount == D("51561.75")
    text = credit_note_printing.render(note, compress=False)
    for expected in (b"43,696.40", b"7,865.35", b"51,561.75"):
        assert expected in text, expected
    for hidden in (b"SSCL", b"909.23", b"42,787.17"):
        assert hidden not in text, hidden
