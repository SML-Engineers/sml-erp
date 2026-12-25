# ruff: noqa: F811 - the fixtures imported from other tests are used by name
"""A set after the quotation (owner, 25 Dec 2026): the order has one line in sets, each part of
the set is made on its own job, and a set may be delivered part by part ("sometimes we deliver
it partially"). Only whole sets are invoiced (the owner has not said otherwise yet). The parts
here are made up."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounting.models import TaxCode
from apps.inventory.models import Item, StockMovement
from apps.production import jobs
from apps.production import orders as production_orders
from apps.production.jobs import JobError
from apps.production.orders import OrderError
from apps.sales import deliveries, delivery_printing, invoices
from apps.sales.deliveries import LineInput, PartInput
from apps.sales.models import DeliveryNote, SalesOrder
from apps.sales.services import LineInput as QuoteLine
from apps.sales.services import SalesError

from .test_access import as_user, person
from .test_customer_receipts import bank, cashier, pay  # noqa: F401 - fixtures
from .test_job_orders import stocked
from .test_tax_invoices import (  # noqa: F401 - fixtures
    accountant,
    director,
    executive,
    make_order,
    setup,
    stores,
)

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
OS = SalesOrder.Status


@pytest.fixture
def planner():
    return person("planner@sml.lk", "production_planner", divisions=["WS", "IM"])


@pytest.fixture
def order(executive, director):
    """2 sets of spacer rings at 9,000.00 a set; a set holds one ring ID 100, one ID 102 and
    two ID 104."""
    return make_order(
        executive,
        director,
        QuoteLine(
            description="Spacer ring set, 3 sizes",
            quantity="2",
            unit="set",
            unit_price="9000.00",
            is_set=True,
            tax_code=TaxCode.objects.get(code="VAT-SSCL"),
        ),
        QuoteLine(
            description="Spacer ring ID 100",
            quantity="",
            unit_price="",
            drawing_no="SR-100",
            qty_per_set="1",
        ),
        QuoteLine(
            description="Spacer ring ID 102",
            quantity="",
            unit_price="",
            drawing_no="SR-102",
            qty_per_set="1",
        ),
        QuoteLine(
            description="Spacer ring ID 104",
            quantity="",
            unit_price="",
            drawing_no="SR-104",
            qty_per_set="2",
        ),
    )


def the_line(order):
    return order.lines.get()


def parts(order):
    return deliveries.set_parts(the_line(order))


def deliver(stores, order, *pieces, sets=None):
    line = the_line(order)
    given = [PartInput(p, q) for p, q in zip(parts(order), pieces, strict=False) if q]
    note = deliveries.create(stores, order, lines=[LineInput(line, sets or "", parts=given)])
    return deliveries.issue(stores, note)


def status_of(order):
    order.refresh_from_db()
    return order.status


def test_the_order_has_one_line_in_sets(order):
    line = the_line(order)
    assert line.unit == "set" and line.quantity == 2 and line.amount == Decimal("18000.00")
    assert [p.drawing_no for p in parts(order)] == ["SR-100", "SR-102", "SR-104"]


def test_parts_of_a_set_can_go_first_and_the_set_is_invoiced_when_whole(order, stores, accountant):
    first = deliver(stores, order, "2", "2")  # both sets' ID 100 and 102 rings, no ID 104
    assert first.lines.get().quantity == 0
    assert status_of(order) == OS.PARTLY_DELIVERED
    # The order shows which parts are still to come.
    left = {
        x["part"].drawing_no: x["left"] for x in deliveries.set_progress(order)[the_line(order).pk]
    }
    assert left == {"SR-100": 0, "SR-102": 0, "SR-104": 4}
    # Nothing to invoice yet: no set is whole.
    assert not invoices.orders_to_invoice(accountant).filter(pk=order.pk).exists()
    second = deliver(stores, order, None, None, "4")
    assert second.lines.get().quantity == 2
    assert status_of(order) == OS.DELIVERED
    invoice = invoices.create(accountant, order)
    line = invoice.lines.get()
    assert line.quantity == 2 and line.unit == "set" and line.amount == Decimal("18000.00")
    assert "1 set = 4 pcs" in line.description


def test_one_whole_set_out_of_two_is_invoiced(order, stores, accountant):
    note = deliver(stores, order, "1", "1", "3")
    assert note.lines.get().quantity == 1
    assert invoices.create(accountant, order).lines.get().quantity == 1


def test_a_quantity_of_sets_sends_every_part(order, stores):
    note = deliver(stores, order, sets="1")
    assert note.lines.get().quantity == 1
    got = {x.part.drawing_no: x.quantity for x in note.lines.get().set_parts.select_related("part")}
    assert got == {"SR-100": 1, "SR-102": 1, "SR-104": 2}


def test_more_pieces_of_a_part_than_ordered_are_refused(order, stores):
    deliver(stores, order, None, None, "3")
    with pytest.raises(SalesError, match="Spacer ring ID 104: only 1 pcs"):
        deliver(stores, order, None, None, "2")


def test_an_earlier_part_delivery_is_cancelled_after_the_later_one(order, stores):
    manager = person("salesmanager@sml.lk", "sales_manager", all_divisions=True)
    first = deliver(stores, order, "2", "2")
    second = deliver(stores, order, None, None, "4")
    with pytest.raises(SalesError, match=f"{second.number} delivered more of the same set"):
        deliveries.cancel(manager, first, "Wrong rings")
    deliveries.cancel(manager, second, "Wrong rings")
    deliveries.cancel(manager, first, "Wrong rings")
    assert status_of(order) == OS.OPEN


def test_the_printed_note_says_what_left(order, stores):
    note = deliver(stores, order, "1")
    pdf = delivery_printing.render(note, compress=False)
    assert b"On this note: 1 pcs Spacer ring ID 100" in pdf


def test_the_screen_sends_pieces_of_each_part(order, stores):
    client = as_user(stores)
    a, b, c = parts(order)
    body = {
        "order": order.pk,
        "lines": [
            {
                "order_line": the_line(order).pk,
                "quantity": "",
                "parts": [{"part": a.pk, "quantity": "2"}, {"part": c.pk, "quantity": ""}],
            }
        ],
    }
    response = client.post("/api/v1/delivery-notes/", body, format="json")
    assert response.status_code == 201, response.content
    row = response.json()["lines"][0]
    assert [p["quantity"] for p in row["set_parts"]] == ["2.000", None, None]
    assert row["set_parts"][2]["to_deliver"] == "4.000"


# --- Production -------------------------------------------------------------------------------


def ring_items(accountant):
    return [
        stocked(
            accountant,
            f"SR-{n}",
            f"Spacer ring ID {n}",
            "finished",
            "pcs",
            [("L1", "10", "1000.00")],
        )
        for n in (100, 102, 104)
    ]


def job(planner, order, part, quantity, **more):
    values = {
        "purpose": "sales",
        "sales_line": the_line(order).pk,
        "set_part": part.pk,
        "quantity": quantity,
        "due_date": TODAY + timedelta(days=14),
    }
    return jobs.create(planner, values | more)


def test_each_part_of_a_set_has_its_own_job(order, planner, accountant):
    ring_items(accountant)
    a, b, c = parts(order)
    made = job(planner, order, c, "4")
    # The part comes from the drawing number when no part code is given.
    assert made.item.code == "SR-104" and made.drawing_no == "SR-104"
    assert made.set_part == c
    with pytest.raises(JobError, match="ID 104: 0 pcs left to make"):
        job(planner, order, c, "1")
    with pytest.raises(JobError, match="choose which of its parts"):
        job(planner, order, a, "2", set_part="")
    # The open sales lines list each part still to plan.
    rows = [r for r in production_orders.sales_lines(planner) if r["id"] == the_line(order).pk]
    assert [r["set_part"]["drawing_no"] for r in rows] == ["SR-100", "SR-102"]
    assert rows[0]["left"] == "2"


def test_a_set_is_not_made_on_a_production_order(order, planner, accountant):
    ring_items(accountant)
    with pytest.raises(OrderError, match="make each of its parts on a job order"):
        production_orders._sales_line(planner, the_line(order).pk, order.division)


def test_parts_made_on_jobs_leave_stock_part_by_part(order, planner, accountant, stores):
    ring_items(accountant)
    a, b, c = parts(order)
    job(planner, order, a, "2")
    job(planner, order, c, "4")
    note = deliver(stores, order, "2", None, "4")
    rows = {x.part.drawing_no: x for x in note.lines.get().set_parts.select_related("part", "item")}
    assert rows["SR-100"].item.code == "SR-100" and rows["SR-100"].cost == Decimal("200.00")
    assert rows["SR-104"].cost == Decimal("400.00")
    assert note.lines.get().cost == Decimal("600.00")
    assert note.cost_entry_id
    out = StockMovement.objects.filter(kind="delivered", journal_entry=note.cost_entry)
    assert {m.item.code: m.quantity for m in out} == {"SR-100": -2, "SR-104": -4}
    # Cancelled, the pieces come back.
    manager = person("salesmanager@sml.lk", "sales_manager", all_divisions=True)
    deliveries.cancel(manager, DeliveryNote.objects.get(pk=note.pk), "Wrong truck")
    back = StockMovement.objects.filter(kind="undeliver")
    assert sorted(m.quantity for m in back) == [2, 4]
    assert Item.objects.get(code="SR-104")


# --- The full set invoiced early, when the customer agrees (owner, 25 Dec 2026) -------------


def test_the_customer_agrees_to_the_full_invoice_before_the_last_parts(
    order, stores, accountant, cashier, bank
):
    first = deliver(stores, order, "2", "2")  # ID 104 rings still to come
    row = first.lines.get()
    assert deliveries.can_invoice_whole_set(accountant, row)
    with pytest.raises(SalesError, match="what the customer agreed"):
        deliveries.invoice_whole_set(accountant, first, row.pk, "")
    deliveries.invoice_whole_set(accountant, first, row.pk, "Full invoice agreed by phone")
    row.refresh_from_db()
    assert row.invoice_quantity == 2 and row.whole_set_by == accountant
    invoice = invoices.issue(accountant, invoices.create(accountant, order))
    assert invoice.lines.get().quantity == 2 and invoice.lines.get().amount == Decimal("18000.00")
    # The rings still to come stay on the order and are delivered later, never invoiced again.
    left = {
        x["part"].drawing_no: x["left"] for x in deliveries.set_progress(order)[the_line(order).pk]
    }
    assert left["SR-104"] == 4
    assert status_of(order) == OS.PARTLY_DELIVERED
    last = deliver(stores, order, None, None, "4")
    assert last.lines.get().quantity == 2 and last.lines.get().invoice_quantity == 0
    assert not invoices.orders_to_invoice(accountant).filter(pk=order.pk).exists()
    # Everything delivered and invoiced: the order is complete.
    assert status_of(order) == OS.COMPLETED
    # The customer may pay part of the invoice.
    receipt = pay(cashier, bank, (invoice, "5000.00"))
    assert receipt.allocations.get().amount == Decimal("5000.00")


def test_a_set_is_never_invoiced_in_full_twice(order, stores, accountant):
    first = deliver(stores, order, "1")
    deliveries.invoice_whole_set(accountant, first, first.lines.get().pk, "Agreed")
    second = deliver(stores, order, "1")
    assert not deliveries.can_invoice_whole_set(accountant, second.lines.get())
    with pytest.raises(SalesError, match="every set is already invoiced"):
        deliveries.invoice_whole_set(accountant, second, second.lines.get().pk, "Agreed")
    with pytest.raises(SalesError, match="every set is already invoiced"):
        deliveries.invoice_whole_set(accountant, first, first.lines.get().pk, "Again")


def test_one_whole_set_then_the_rest_in_full(order, stores, accountant):
    first = deliver(stores, order, "1", "1", "2")  # one whole set
    invoices.issue(accountant, invoices.create(accountant, order))
    second = deliver(stores, order, "1")
    deliveries.invoice_whole_set(accountant, second, second.lines.get().pk, "Agreed")
    assert second.lines.get().invoice_quantity == 1
    assert invoices.create(accountant, order).lines.get().quantity == 1
    assert first.lines.get().invoice_quantity == 1


def test_only_those_who_prepare_invoices_invoice_a_set_early(order, stores):
    first = deliver(stores, order, "1")
    assert not deliveries.can_invoice_whole_set(stores, first.lines.get())
    with pytest.raises(SalesError, match="prepare tax invoices"):
        deliveries.invoice_whole_set(stores, first, first.lines.get().pk, "Agreed")


def test_an_issued_line_changes_only_by_the_full_set_invoice(order, stores):
    from django.db import IntegrityError, InternalError, transaction

    from apps.sales.models import DeliveryNoteLine, DeliveryNoteSetPart

    row = deliver(stores, order, "1").lines.get()
    with pytest.raises((IntegrityError, InternalError, Exception)), transaction.atomic():
        DeliveryNoteLine.objects.filter(pk=row.pk).update(quantity=1)
    with pytest.raises((IntegrityError, InternalError, Exception)), transaction.atomic():
        DeliveryNoteSetPart.objects.filter(line=row).update(quantity=5)


def test_the_screen_invoices_the_full_set(order, stores, executive):
    first = deliver(stores, order, "2")
    client = as_user(executive)
    body = client.get(f"/api/v1/delivery-notes/{first.pk}/").json()
    line = body["lines"][0]
    assert line["can_invoice_whole_set"] and line["invoice_quantity"] == "0.000"
    url = f"/api/v1/delivery-notes/{first.pk}/lines/{line['note_line']}/whole-set/"
    response = client.post(url, {"reason": "Customer agreed"}, format="json")
    assert response.status_code == 200, response.content
    line = response.json()["lines"][0]
    assert line["invoice_quantity"] == "2.000" and line["whole_set"]["reason"] == "Customer agreed"
