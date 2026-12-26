# ruff: noqa: F811 - the fixtures imported from other tests are used by name
"""A proforma for the whole sales order, at any time (owner, 26 Dec 2026: "allow them to create
a P/I for the whole order at any time"): from a confirmed order, before or after deliveries,
also a repeat order with no quotation. It is not a tax invoice and posts nothing."""

from decimal import Decimal

import pytest
from django.db import transaction
from django.db.utils import DatabaseError

from apps.accounting import services as chart
from apps.accounting.models import DetailType, JournalEntry
from apps.masters import banking
from apps.sales import advances, orders, proforma_printing, proformas
from apps.sales.models import ProformaInvoice, SalesOrder
from apps.sales.services import SalesError

from .test_access import as_user, person
from .test_sales_orders import (  # noqa: F401
    TODAY,
    director,
    executive,
    from_quote,
    repeat,
    unilever,
    won,
)

pytestmark = pytest.mark.django_db
S = SalesOrder.Status


@pytest.fixture
def approved(executive, director, unilever):
    """A repeat order with no quotation, confirmed and approved: 20,000 caps at 2.30 less 2%."""
    order = repeat(executive, unilever, discount_pct="2", payment_terms="30 days")
    orders.confirm(executive, order)
    return orders.approve(director, SalesOrder.objects.get(pk=order.pk), "Same price")


def test_a_proforma_for_a_repeat_order_with_no_quotation(approved, executive):
    assert approved.quotation is None and approved.status == S.OPEN
    p = proformas.from_order(executive, approved)
    assert (p.sales_order, p.quotation, p.status) == (approved, None, "draft")
    assert (p.customer, p.division, p.currency) == (
        approved.customer,
        approved.division,
        approved.currency,
    )
    assert (p.payment_terms, p.customer_po, p.discount_pct) == (
        "30 days",
        "UL/PO/8001",
        Decimal("2.00"),
    )
    line = p.lines.get()
    assert (line.order_line, line.quantity, line.unit_price) == (
        approved.lines.get(),
        Decimal("20000.000"),
        Decimal("2.30"),
    )
    assert p.subtotal == approved.subtotal == Decimal("45080.00")
    assert p.total_amount == approved.total_amount
    proformas.issue(executive, p)
    # Not a tax invoice: nothing is posted.
    assert JournalEntry.objects.count() == 0
    assert proforma_printing.render(p)[:4] == b"%PDF"


def test_the_printed_proforma_names_the_sales_order(approved, executive, monkeypatch):
    seen = {}
    real = proforma_printing.Document

    def spy(*args, **kwargs):
        seen["refs"] = kwargs.get("other_refs")
        return real(*args, **kwargs)

    monkeypatch.setattr(proforma_printing, "Document", spy)
    proforma_printing.render(proformas.from_order(executive, approved))
    assert f"Sales order: {approved.number}" in seen["refs"]


def test_only_a_confirmed_order(executive, unilever, director):
    order = repeat(executive, unilever)
    with pytest.raises(SalesError, match="draft: a proforma is made from a confirmed order"):
        proformas.from_order(executive, order)
    order = orders.confirm(executive, order)
    with pytest.raises(SalesError, match="awaiting approval"):
        proformas.from_order(executive, order)
    order = orders.approve(director, SalesOrder.objects.get(pk=order.pk), "ok")
    order = orders.cancel(executive, order, "Customer cancelled")
    with pytest.raises(SalesError, match="cancelled"):
        proformas.from_order(executive, order)


def test_a_partly_delivered_or_delivered_order(approved, executive):
    for state in (S.PARTLY_DELIVERED, S.DELIVERED, S.COMPLETED):
        SalesOrder.objects.filter(pk=approved.pk).update(status=state)
        order = SalesOrder.objects.get(pk=approved.pk)
        p = proformas.from_order(executive, order, again=True)
        assert p.lines.get().quantity == Decimal("20000.000")  # the whole order


def test_a_second_proforma_for_the_same_order_is_asked_for(approved, executive):
    first = proformas.from_order(executive, approved)
    with pytest.raises(SalesError, match=f"{first.number} already exists for this sales order"):
        proformas.from_order(executive, approved)
    assert proformas.from_order(executive, approved, again=True).pk != first.pk


def test_a_draft_changes_quantities_of_the_orders_lines_only(approved, executive, from_quote):
    p = proformas.from_order(executive, approved)
    mine = approved.lines.get()
    p = proformas.save(
        executive,
        p,
        lines=[proformas.LineInput(None, "5000", order_line=mine, cartons="10")],
    )
    line = p.lines.get()
    assert (line.quantity, line.unit_price, line.cartons) == (
        Decimal("5000.000"),
        mine.unit_price,
        10,
    )
    other = from_quote.lines.get()
    with pytest.raises(SalesError, match="choose a line of the sales order"):
        proformas.save(executive, p, lines=[proformas.LineInput(None, "1", order_line=other)])
    with pytest.raises(SalesError, match="Each line of the sales order can appear once"):
        proformas.save(
            executive,
            p,
            lines=[
                proformas.LineInput(None, "1", order_line=mine),
                proformas.LineInput(None, "2", order_line=mine),
            ],
        )


def test_no_sales_order_is_made_from_it(approved, executive):
    p = proformas.issue(executive, proformas.from_order(executive, approved))
    with pytest.raises(SalesError, match=f"was made from sales order {approved.number}"):
        orders.from_proforma(executive, p)


def test_its_issued_order_never_changes(approved, executive, from_quote):
    p = proformas.issue(executive, proformas.from_order(executive, approved))
    with pytest.raises(DatabaseError, match="cannot be changed"), transaction.atomic():
        ProformaInvoice.objects.filter(pk=p.pk).update(sales_order=from_quote)


def test_an_advance_against_it_is_the_orders(approved, executive, unilever):
    p = proformas.issue(executive, proformas.from_order(executive, approved))
    accountant = person("accountant@sml.lk", "accountant", all_divisions=True)
    cashier = person("cashier@sml.lk", "cashier", all_divisions=True)
    ledger = chart.create_account(
        accountant,
        name="Bank",
        account_type="bank",
        detail_type=DetailType.objects.get(name="Current account"),
        number="1030",
    )
    bank = banking.create_account(
        accountant,
        code="bank",
        kind="current",
        name="Bank",
        bank_name="HNB",
        account_number="1000123456",
        ledger_account=ledger.pk,
    )
    advance = advances.record(
        cashier,
        customer=unilever,
        account=bank,
        method="transfer",
        amount="10000",
        receipt_date=TODAY,
        reference="CEFT 4",
        proforma=p,
    )
    assert (advance.proforma, advance.sales_order, advance.quotation, advance.division) == (
        p,
        approved,
        None,
        approved.division,
    )


def test_the_api_makes_and_changes_one(approved, executive):
    client = as_user(executive)
    made = client.post("/api/v1/proformas/", {"sales_order": approved.pk}, format="json")
    assert made.status_code == 201, made.content
    body = made.json()
    assert body["quotation"] is None
    assert body["sales_order"] == {"id": approved.pk, "number": approved.number}
    assert body["can_make_sales_order"] is False
    mine = approved.lines.get()
    assert [x["id"] for x in body["quotation_lines"]] == [mine.pk]
    assert body["lines"][0]["quotation_line"] == mine.pk
    again = client.post("/api/v1/proformas/", {"sales_order": approved.pk}, format="json")
    assert again.status_code == 400 and "Make another proforma?" in again.json()["detail"]
    changed = client.put(
        f"/api/v1/proformas/{body['id']}/",
        {"lines": [{"quotation_line": mine.pk, "quantity": "8000"}]},
        format="json",
    )
    assert changed.status_code == 200, changed.content
    assert changed.json()["lines"][0]["quantity"] == "8000.000"
    listed = client.get(f"/api/v1/proformas/?sales_order={approved.pk}").json()
    assert [x["id"] for x in listed] == [body["id"]]


def test_the_api_refuses_an_order_it_cannot_see(approved):
    other = person("other@sml.lk", "sales_executive", all_divisions=True)
    response = as_user(other).post(
        "/api/v1/proformas/", {"sales_order": approved.pk}, format="json"
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Choose one of your sales orders."


def test_a_quotation_proforma_still_works(won, executive):
    p = proformas.create(executive, won)
    assert p.quotation == won and p.sales_order is None
    assert p.lines.get().quotation_line == won.lines.get()
