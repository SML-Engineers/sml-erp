# ruff: noqa: F811 - fixtures of other test modules are imported and used by name
"""Receivables and sales reports from the QuickBooks lists (owner, 25 Dec 2026, group 2)."""

from datetime import timedelta
from decimal import Decimal

import pytest

from apps.accounting import report_builder as rb
from apps.sales import receivable_reports as rr

from .test_access import as_user, person
from .test_receivables import (  # noqa: F401
    TODAY,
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
D = Decimal
URL = "/api/v1/receivables/"


def test_open_invoices_and_collections(overdue, accountant):
    (row,) = rr.open_invoices(accountant, TODAY)
    assert (row["number"], row["bucket"], row["days_overdue"]) == (overdue.number, "d30", 15)
    assert row["open"] == overdue.total_amount
    (late,) = rr.open_invoices(accountant, TODAY, overdue_only=True)
    assert late["phone"] == overdue.customer.phone
    # Twenty days ago it was not yet due, so there was nothing to collect.
    assert rr.open_invoices(accountant, TODAY - timedelta(days=20), overdue_only=True) == []
    api = as_user(accountant)
    got = api.get(f"{URL}open-invoices/", {"overdue": "1"})
    assert got.status_code == 200 and got.data["rows"][0]["band"] == "1-30 days"
    assert got.data["total_lkr"] == f"{overdue.total_lkr:.2f}"
    for fmt in ("xlsx", "pdf"):
        assert api.get(f"{URL}open-invoices/", {"export": fmt}).status_code == 200


def test_invoices_with_the_payments_received(overdue, cashier, accountant, bank):
    receipt = pay(cashier, accountant, bank, overdue, "10000.00")
    start = TODAY - timedelta(days=60)
    (row,) = rr.invoices_and_payments(accountant, start, TODAY)
    assert [(x["kind"], x["number"], x["amount"]) for x in row["taken"]] == [
        ("receipt", receipt.number, D("10000.00"))
    ]
    assert row["open"] == overdue.total_amount - D("10000.00")
    api = as_user(accountant)
    params = {"from": start.isoformat(), "to": TODAY.isoformat()}
    got = api.get(f"{URL}invoices-and-payments/", params)
    assert got.data["rows"][0]["taken"][0]["what"] == "Receipt"
    assert api.get(f"{URL}invoices-and-payments/", params | {"export": "pdf"}).status_code == 200


def test_delivered_but_not_invoiced(overdue, accountant):
    (row,) = rr.unbilled_deliveries(accountant, TODAY)
    assert (row["quantity"], row["value"]) == (D("30.000"), D("69450.00"))  # 30 x 2,315.00
    got = as_user(accountant).get(f"{URL}unbilled-deliveries/")
    assert got.data["total_lkr"] == "69450.00"


def test_sales_by_salesperson_days_to_pay_and_price_list(
    overdue, cashier, accountant, bank, executive
):
    start = TODAY - timedelta(days=60)
    (rep,) = rr.sales_by_rep(accountant, start, TODAY)
    # The sale is the salesperson's who made the quotation, before tax.
    assert (rep["salesperson"], rep["invoices"], rep["value_lkr"]) == (
        executive.full_name,
        1,
        D("46300.00"),
    )
    pay(cashier, accountant, bank, overdue, f"{overdue.total_amount:.2f}")
    (paid,) = rr.days_to_pay(accountant, TODAY.replace(day=1), TODAY)
    assert (paid["average_days"], paid["average_late"]) == (D("45.0"), D("15.0"))
    (price,) = rr.price_list(accountant)
    assert (price["rate"], price["invoice"]) == (D("2315.00"), overdue.number)
    api = as_user(accountant)
    for path in ("sales-by-rep/", "days-to-pay/", "price-list/"):
        assert api.get(f"{URL}{path}", {"from": start.isoformat()}).status_code == 200
        assert api.get(f"{URL}{path}", {"export": "xlsx"}).status_code == 200
    # Someone with neither Sales nor Accounting sees none of it.
    other = as_user(person("hr@sml.lk", "hr_payroll_officer", all_divisions=True))
    assert other.get(f"{URL}price-list/").status_code == 403


def test_invoice_lines_in_the_report_builder(overdue, accountant):
    d = rb.parse(
        accountant,
        {"source": "invoice_lines", "columns": ["number", "salesperson", "quantity", "amount_lkr"]},
    )
    result = rb.run(accountant, d)
    line, total = result["rows"]
    assert line["cells"]["number"] == overdue.number
    assert (line["cells"]["amount_lkr"], total["kind"]) == ("46300.00", "total")
