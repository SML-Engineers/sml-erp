# ruff: noqa: F811 - fixtures of other test modules are imported and used by name
"""Payables reports and contact lists from the QuickBooks lists (owner, 25 Dec 2026,
group 3)."""

from decimal import Decimal

import pytest

from apps.purchasing import payable_reports

from .test_access import as_user, may_download, person
from .test_payables import (  # noqa: F401
    TODAY,
    accountant,
    bank,
    cashier,
    clerk,
    director,
    memory_storage,
    part_paid,
    voucher,
)

pytestmark = pytest.mark.django_db
D = Decimal


def test_bills_owed_by_age(part_paid, accountant):
    (row,) = payable_reports.open_bills(accountant, TODAY)
    assert (row["reference"], row["total"], row["open"], row["band"]) == (
        "INV-7",
        D("1000.00"),
        D("600.00"),
        "Not yet due",
    )
    api = as_user(accountant)
    got = api.get("/api/v1/payables/open-bills/")
    assert got.status_code == 200 and got.data["total"] == "600.00"
    assert api.get("/api/v1/payables/open-bills/", {"export": "pdf"}).status_code == 200


def test_bills_with_the_payments_applied(part_paid, accountant):
    (bill,) = payable_reports.bills_and_payments(accountant, TODAY.replace(day=1), TODAY)
    assert [(a["what"], a["number"], a["amount"]) for a in bill["applied"]] == [
        ("Payment", part_paid.number, D("400.00"))
    ]
    assert (bill["paid"], bill["open"]) == (D("400.00"), D("600.00"))
    api = as_user(accountant)
    got = api.get("/api/v1/payables/bills-and-payments/")
    assert got.data["rows"][0]["applied"][0]["amount"] == "400.00"
    assert api.get("/api/v1/payables/bills-and-payments/", {"export": "xlsx"}).status_code == 200
    # The Admin is kept apart from money.
    admin = as_user(person("admin@sml.lk", "system_admin", all_divisions=True))
    assert admin.get("/api/v1/payables/bills-and-payments/").status_code == 403


def test_contact_lists(voucher, accountant):
    api = as_user(accountant)
    got = api.get("/api/v1/payees/contacts/")
    assert got.status_code == 200
    assert "Lanka Steel (Pvt) Ltd" in [r["name"] for r in got.data["rows"]]
    assert "account_number" not in got.data["rows"][0]
    assert api.get("/api/v1/payees/contacts/", {"export": "pdf"}).status_code == 200
    sales = as_user(may_download(person("sales@sml.lk", "sales_executive", all_divisions=True)))
    assert sales.get("/api/v1/customers/contacts/", {"export": "xlsx"}).status_code == 200
    hr = as_user(person("hr@sml.lk", "hr_payroll_officer", all_divisions=True))
    assert hr.get("/api/v1/payees/contacts/").status_code == 403
    assert hr.get("/api/v1/customers/contacts/").status_code == 403
