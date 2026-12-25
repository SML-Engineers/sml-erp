# ruff: noqa: F811 - fixtures imported from other test modules are used by name
"""The detail arrows (owner, 25 Dec 2026): a small arrow beside a customer, supplier, item or
account opens a panel with more about it, and the panel opens the next step (the open
invoices behind a balance). Every panel follows the person's rights on the server."""

from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounting.models import Account
from apps.inventory import items
from apps.inventory.models import IncomingInspection

from . import test_stock as st
from .test_access import as_user, person
from .test_payments import bank, pay  # noqa: F401 - the bank fixture is used by name
from .test_receivables import (  # noqa: F401 - fixtures used by name
    accountant,
    director,
    executive,
    memory_storage,
    order,
    overdue,
    setup,
    stores,
)
from .test_voucher_amendments import approved

pytestmark = pytest.mark.django_db
TODAY = timezone.localdate()
D = Decimal


def panel(user, path):
    return as_user(user).get(f"/api/v1/details/{path}/")


# --- Customer ----------------------------------------------------------------------------------


def test_a_customer_panel_lists_orders_still_to_deliver(order, executive):
    (o,) = panel(executive, f"customer/{order.customer_id}").json()["open_orders"]
    assert (o["number"], o["status"], o["link"]) == (
        order.number,
        "open",
        f"/sales-orders/{order.pk}",
    )


def test_a_customer_panel_shows_what_it_owes_and_its_open_orders(overdue, accountant, executive):
    customer = overdue.customer
    body = panel(executive, f"customer/{customer.pk}").json()
    assert (body["code"], body["name"], body["payment_terms_days"]) == (
        customer.code,
        "Lanka Tiles PLC",
        30,
    )
    total = f"{overdue.total_lkr:.2f}"
    assert body["balance"] == {
        "open": total,
        "open_count": 1,
        "overdue": total,  # due 15 days ago
        "overdue_count": 1,
        "ledger": total,
    }
    assert body["page"] == f"/customers/{customer.pk}/glance"
    # Every shaft is delivered, so the order is no longer open (as on the Open orders report).
    assert body["open_orders"] == []
    # The Accountant sees the same balance.
    assert panel(accountant, f"customer/{customer.pk}").json()["balance"]["open"] == total


def test_the_balance_opens_the_invoices_behind_it(overdue, accountant):
    body = panel(accountant, f"customer-balance/{overdue.customer_id}").json()
    (row,) = body["rows"]
    assert (row["number"], row["open_lkr"], row["days_overdue"], row["link"]) == (
        overdue.number,
        f"{overdue.total_lkr:.2f}",
        15,
        f"/tax-invoices/{overdue.pk}",
    )
    assert body["total"] == row["open_lkr"]


def test_a_customer_panel_is_refused_without_sales_or_accounts_rights(overdue, stores):
    assert panel(stores, f"customer/{overdue.customer_id}").status_code == 403
    assert panel(stores, f"customer-balance/{overdue.customer_id}").status_code == 403
    # Refused before looking: a customer that does not exist is refused the same way.
    assert panel(stores, "customer/999999").status_code == 403


def test_a_customer_panel_keeps_to_the_person_s_divisions(overdue):
    moulding = person("im-sales@sml.lk", "sales_executive", divisions=("IM",))
    body = panel(moulding, f"customer/{overdue.customer_id}").json()
    # The invoice and order are Workshop documents: not counted and not listed.
    assert (body["balance"]["open"], body["balance"]["open_count"]) == ("0.00", 0)
    assert body["open_orders"] == []
    assert panel(moulding, f"customer-balance/{overdue.customer_id}").json()["rows"] == []


# --- Supplier ----------------------------------------------------------------------------------


@pytest.fixture
def clerk():
    return person("clerk@sml.lk", "clerk", all_divisions=True)


@pytest.fixture
def cashier():
    return person("cashier@sml.lk", "cashier", all_divisions=True)


def test_a_supplier_panel_shows_what_we_owe_and_the_bills_behind_it(
    clerk,
    accountant,
    director,
    cashier,
    bank,
):
    voucher = approved(clerk, accountant, director)
    pay(cashier, voucher, bank, "400.00")
    body = panel(accountant, f"supplier/{voucher.payee_id}").json()
    assert body["code"] == "S0001"
    assert (body["balance"]["open"], body["balance"]["open_count"]) == ("600.00", 1)
    bills = panel(accountant, f"supplier-balance/{voucher.payee_id}").json()
    (row,) = bills["rows"]
    assert (row["number"], row["reference"], row["open"], row["link"]) == (
        voucher.number,
        "INV-7",
        "600.00",
        f"/vouchers/{voucher.pk}",
    )


def test_what_we_owe_is_kept_from_people_who_do_not_see_payables(
    clerk,
    accountant,
    director,
    cashier,
    bank,
):
    voucher = approved(clerk, accountant, director)
    buyer = person("buyer@sml.lk", "purchasing_officer", all_divisions=True)
    body = panel(buyer, f"supplier/{voucher.payee_id}").json()
    assert (body["name"], body["balance"], body["open_orders"]) == (voucher.payee.name, None, [])
    assert panel(buyer, f"supplier-balance/{voucher.payee_id}").status_code == 403
    # The Admin holds no money role (spec 1.1): no balance, and no bills.
    admin = person("admin@sml.lk", "system_admin", all_divisions=True)
    assert panel(admin, f"supplier-balance/{voucher.payee_id}").status_code == 403
    hr = person("hr@sml.lk", "hr_payroll_officer", all_divisions=True)
    assert panel(hr, f"supplier/{voucher.payee_id}").status_code == 403


# --- Item and account --------------------------------------------------------------------------


@pytest.fixture
def buyer():
    return person("buyer@sml.lk", "purchasing_officer", all_divisions=True)


@pytest.fixture
def qc():
    return person("qc@sml.lk", "qc_inspector", divisions=("IM",))


def new_resin(buyer):
    return items.create_item(
        buyer,
        {
            "code": "PP-H-WHITE",
            "name": "PP homopolymer",
            "category": "raw_material",
            "unit": "kg",
            "package_type": "bag",
            "package_tare": "0.1",
        },
    )


def test_an_item_panel_shows_stock_by_store_open_orders_and_last_prices(
    buyer, director, accountant, qc
):
    im_stores = person("im-stores@sml.lk", "store_supervisor", divisions=("IM",))
    resin = new_resin(buyer)
    line = st.bags(buyer, director, im_stores, resin)
    st.inspect(qc, line, IncomingInspection.Decision.ACCEPTED, rejected_packages=[2])
    st.approved_po(buyer, director, resin, "50", "430")  # on order, not yet received

    body = panel(im_stores, f"item/{resin.pk}").json()
    assert body["code"] == "PP-H-WHITE"
    stock = {r["store"]: (r["quantity"], r["value"]) for r in body["stock"]}
    # A storekeeper sees quantities, never values (owner, 12 Nov 2026).
    assert stock == {"IM-MAIN": ("75", None), "IM-REJ": ("25", None)}
    assert body["stock_total"] == "75" and body["sees_values"] is False

    seen = panel(buyer, f"item/{resin.pk}").json()
    assert [(r["ordered"], r["received"]) for r in seen["on_order"]] == [("50", "0")]
    assert [r["unit_price"] for r in seen["last_prices"]] == ["430.00", "420.00"]
    # The Accountant may see costs: the stock is valued at the PO price.
    valued = panel(accountant, f"item/{resin.pk}").json()
    assert {r["store"]: r["value"] for r in valued["stock"]}["IM-MAIN"] == "31500.00"

    # Found by its code too, where a page knows only the code.
    assert panel(buyer, f"item/code/{resin.code}").json()["id"] == resin.pk

    hr = person("hr@sml.lk", "hr_payroll_officer", all_divisions=True)
    assert panel(hr, f"item/{resin.pk}").status_code == 403


def test_an_account_panel_shows_its_balance_and_latest_lines(buyer, director, accountant, qc):
    im_stores = person("im-stores@sml.lk", "store_supervisor", divisions=("IM",))
    resin = new_resin(buyer)
    line = st.bags(buyer, director, im_stores, resin)
    st.inspect(qc, line, IncomingInspection.Decision.ACCEPTED, rejected_packages=[2])
    inventory = Account.objects.get(number="1210")

    body = panel(accountant, f"account/{inventory.pk}").json()
    assert (body["balance"], body["normal"], body["debit"], body["credit"]) == (
        "31500.00",
        "debit",
        "31500.00",
        "0.00",
    )
    (recent,) = body["recent"]
    assert (recent["debit"], recent["source_page"]) == (
        "31500.00",
        f"/goods-receipts/{line.receipt_id}",
    )
    assert body["page"] == f"/journal?account={inventory.pk}"
    assert panel(im_stores, f"account/{inventory.pk}").status_code == 403


def test_a_parent_account_includes_its_sub_accounts(accountant, buyer, director, qc):
    im_stores = person("im-stores@sml.lk", "store_supervisor", divisions=("IM",))
    resin = new_resin(buyer)
    st.inspect(qc, st.bags(buyer, director, im_stores, resin), rejected_packages=[2])
    inventory = Account.objects.get(number="1210")
    parent = Account.objects.create(
        name="Stock",
        account_type=inventory.account_type,
        detail_type=inventory.detail_type,
        number="1200X",
    )
    Account.objects.filter(pk=inventory.pk).update(parent=parent)
    body = panel(accountant, f"account/{parent.pk}").json()
    assert (body["balance"], body["includes_sub_accounts"]) == ("31500.00", True)
    assert body["recent"][0]["account"] == inventory.name
