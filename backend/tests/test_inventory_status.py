# ruff: noqa: F811 - fixtures of other test modules are imported and used by name
"""Inventory status, also by supplier (owner, 25 Dec 2026, group 4)."""

import pytest

from apps.inventory.status_report import inventory_status

from .test_access import as_user, person
from .test_stock import approved_po, bags, buyer, director, inspect, qc, resin, stores  # noqa: F401

pytestmark = pytest.mark.django_db


def test_on_hand_on_order_and_the_last_supplier(buyer, director, stores, qc, resin):
    inspect(qc, bags(buyer, director, stores, resin))  # 100 kg received and accepted
    approved_po(buyer, director, resin, qty="50", price="430")  # 50 kg still to come
    (row,) = inventory_status(director, sees_values=True)
    assert (row["code"], row["on_hand"], row["on_order"], row["available"]) == (
        "PP-H-WHITE",
        "100",
        "50",
        "150",
    )
    assert (row["supplier"], row["last_price"]) == ("SDD Polymer", "LKR 430.00")
    assert row["value"] == "42000.00"
    (hidden,) = inventory_status(stores, sees_values=False)
    assert "value" not in hidden

    api = as_user(director)
    got = api.get("/api/v1/stock/status/", {"by": "supplier"})
    assert got.status_code == 200 and got.data["suppliers"][0]["supplier"] == "SDD Polymer"
    for fmt in ("xlsx", "pdf"):
        assert api.get("/api/v1/stock/status/", {"export": fmt}).status_code == 200
    # Stores staff see quantities only.
    got = as_user(stores).get("/api/v1/stock/status/")
    assert got.data["sees_values"] is False and "value" not in got.data["rows"][0]
    hr = as_user(person("hr@sml.lk", "hr_payroll_officer", all_divisions=True))
    assert hr.get("/api/v1/stock/status/").status_code == 403
