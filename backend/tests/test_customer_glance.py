# ruff: noqa: F811 - fixtures imported from other test modules are used by name
"""One customer at a glance (owner, 25 Dec 2026): what the customer owes, open orders,
deliveries and last prices on one page, with figures that agree with Receivables and the
reports, and each part following the person's own rights."""

from decimal import Decimal

import pytest
from django.utils import timezone

from apps.masters import customers
from apps.sales import advances, deliveries, receivables

from . import test_tax_invoices as base
from .test_access import as_user, person
from .test_receivables import (  # noqa: F401
    accountant,
    bank,
    cashier,
    director,
    executive,
    memory_storage,
    order,
    overdue,
    pay,
    setup,
    stores,
)

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
D = Decimal


def url(customer_id: int) -> str:
    return f"/api/v1/customers/{customer_id}/glance/"


def test_what_the_customer_owes_agrees_with_receivables(overdue, accountant):
    customer = overdue.customer
    body = as_user(accountant).get(url(customer.pk)).json()
    owed = body["owed"]
    aging = receivables.aging(accountant, TODAY, customer)[0]
    assert owed["open_lkr"] == aging["total"] == f"{overdue.total_lkr:.2f}"
    # Invoiced 45 days ago on 30 days' terms: 15 days overdue, in the 1-30 band.
    assert owed["overdue_lkr"] == owed["open_lkr"] and owed["overdue_count"] == 1
    assert owed["oldest_days_overdue"] == 15
    bands = {b["key"]: b["amount_lkr"] for b in owed["buckets"]}
    assert bands["d30"] == aging["d30"] == owed["open_lkr"]
    assert bands["current"] == "0.00"
    assert [i["number"] for i in owed["open_invoices"]] == [overdue.number]
    assert owed["open_invoices"][0]["days_overdue"] == 15
    # No credit limit: no headroom.
    assert owed["credit_limit"] is None and owed["headroom_lkr"] is None


def test_a_payment_takes_the_invoice_off_what_is_owed(overdue, cashier, accountant, bank):
    pay(cashier, accountant, bank, overdue, overdue.total_amount)
    body = as_user(accountant).get(url(overdue.customer_id)).json()
    assert body["owed"]["open_lkr"] == "0.00" and body["owed"]["open_invoices"] == []
    assert body["recent_invoices"][0]["open_lkr"] == "0.00"
    assert body["recent_receipts"][0]["amount_lkr"] == f"{overdue.total_amount:.2f}"


def test_headroom_is_the_limit_less_what_is_owed_and_advances_count(overdue, accountant, director):
    customer = overdue.customer
    customers.set_credit_terms(
        director, customer, credit_limit=D("200000.00"), payment_terms_days=30, reason="Agreed"
    )
    body = as_user(accountant).get(url(customer.pk)).json()["owed"]
    owed = overdue.total_lkr - receivables.advances_held(customer)
    assert body["owed_lkr"] == f"{owed:.2f}"
    assert body["headroom_lkr"] == f"{D('200000.00') - owed:.2f}"
    assert body["over_limit"] is False
    assert receivables.exposure(customer).owed == owed  # the credit check agrees


def test_delivered_but_not_invoiced_and_the_last_price(overdue, accountant):
    customer = overdue.customer
    body = as_user(accountant).get(url(customer.pk)).json()
    notes = body["deliveries"]
    # 30 shafts left on a delivery note with no issued invoice yet.
    assert notes["not_invoiced_notes"] == 1
    assert notes["not_invoiced_lkr"] == f"{deliveries.not_invoiced_lkr(customer, besides=None):.2f}"
    assert sorted(n["invoiced"] for n in notes["recent"]) == [False, True]
    (price,) = body["last_prices"]
    assert (price["unit_price"], price["quantity"], price["invoice"]) == (
        "2315.00",
        "20",
        overdue.number,
    )
    assert price["times"] == 1


def test_open_orders_count_as_the_open_orders_report(order, accountant, executive):
    body = as_user(accountant).get(url(order.customer_id)).json()
    opened = body["open_orders"]
    assert opened["count"] == 1 and opened["rows"][0]["number"] == order.number
    assert opened["rows"][0]["next_due"] is not None
    assert opened["deliveries_due"][0]["order"] == order.number
    # A fully delivered order is no longer open.
    base.deliver(person("st2@sml.lk", "store_supervisor", all_divisions=True), order, "50")
    assert as_user(accountant).get(url(order.customer_id)).json()["open_orders"]["count"] == 0


def test_each_part_follows_the_person_s_rights(overdue, executive):
    customer_id = overdue.customer_id
    hr = as_user(person("hr@sml.lk", "hr_payroll_officer", all_divisions=True))
    assert hr.get(url(customer_id)).status_code == 403
    # The Sales Executive has no payments rights: no receipts part, not an empty one.
    body = as_user(executive).get(url(customer_id)).json()
    assert body["recent_receipts"] is None
    assert body["owed"] is not None and body["open_orders"] is not None


def test_other_divisions_figures_are_not_shown(overdue):
    moulding = person("im@sml.lk", "sales_manager", divisions=["IM"])
    body = as_user(moulding).get(url(overdue.customer_id)).json()
    assert body["owed"]["open_lkr"] == "0.00" and body["owed"]["open_invoices"] == []
    assert body["last_prices"] == [] and body["recent_invoices"] == []
    assert body["deliveries"]["recent"] == [] and body["open_orders"]["count"] == 0


def test_an_unknown_customer(accountant):
    assert as_user(accountant).get(url(999999)).status_code == 404


def test_advances_held_lower_what_is_owed(overdue, accountant, cashier, bank):
    customer = overdue.customer
    received = advances.record(
        cashier,
        customer=customer,
        account=bank,
        method="transfer",
        amount="10000.00",
        receipt_date=TODAY,
        reference="CEFT 77",
        division=overdue.division,
    )
    advances.approve(accountant, received, "Seen on the bank statement")
    body = as_user(accountant).get(url(customer.pk)).json()["owed"]
    assert body["advances_lkr"] == "10000.00"
    assert body["owed_lkr"] == f"{overdue.total_lkr - D('10000.00'):.2f}"
    assert receivables.exposure(customer).owed == overdue.total_lkr - D("10000.00")


def test_days_to_pay_is_the_snapshot_s(overdue, cashier, accountant, bank):
    from apps.accounting import snapshot

    pay(cashier, accountant, bank, overdue, overdue.total_amount)
    glance = as_user(accountant).get(url(overdue.customer_id)).json()["owed"]["days_to_pay"]
    assert glance == snapshot.customer_tab(accountant, overdue.customer_id)["days_to_pay"]
    # Paid today, 45 days after the invoice and 15 past its due date.
    assert (glance["average_days"], glance["average_late"]) == ("45.0", "15.0")


def test_deliveries_still_to_make_leave_out_what_was_delivered(order, accountant, stores):
    """Round 10 retest: after 15,000 of 30,000 caps left, the page still said 30,000 were
    still to deliver. What was delivered counts against the earliest deliveries first."""
    base.deliver(stores, order, "20")
    body = as_user(accountant).get(url(order.customer_id)).json()["open_orders"]
    (due,) = body["deliveries_due"]
    assert due["quantity"] == "30 pcs"
    # The Open orders report reads the same, with the value of what is left.
    from apps.sales import reports

    (row,) = reports.open_orders(accountant, customer=str(order.customer_id))
    assert row["quantity"] == "30 pcs"
    line = order.lines.get()
    share = (line.amount - line.discount) * 30 / line.quantity
    assert row["value_lkr"] == f"{share.quantize(D('0.01')):.2f}"


def test_quantities_are_grouped_in_thousands(order, stores, accountant):
    from apps.sales import customer_glance

    assert customer_glance._qty(D("15000.000")) == "15,000"
