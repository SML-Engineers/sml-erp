# ruff: noqa: F811 - fixtures from other test modules are imported and used by name
"""Retest round 7 (17 and 18 Dec 2026): one order through every role."""

from datetime import timedelta
from decimal import Decimal

import pytest

from apps.banking import reconcile
from apps.inventory import items
from apps.inventory.models import ReceiptPackage
from apps.masters import costing_rates
from apps.masters.services import MastersError
from apps.production import shift_reports
from apps.production.shift_reports import ShiftReportError

from .test_access import as_user
from .test_bank_reconciliation import END, book, day
from .test_bank_statements import accountant, bank  # noqa: F401
from .test_goods_receipts import buyer, director, po  # noqa: F401
from .test_production_orders import cap, manager, planner  # noqa: F401
from .test_retest_round6 import released, supplier_bags  # noqa: F401
from .test_shift_reports import TODAY, at, clock, press, report, run, supervisor  # noqa: F401

pytestmark = pytest.mark.django_db
D = Decimal


# --- 4: no more kg against a bag label than the bag holds ------------------------------------


@pytest.fixture
def weighed_bags(supplier_bags):  # noqa: F811
    """Bags P1 and P2 of the supplier's lot SL-77, 25 kg each as weighed at the GRN."""
    ReceiptPackage.objects.filter(lot_no__in=supplier_bags).update(quantity=D("25"))
    return supplier_bags


def shift(supervisor, order, materials, day=TODAY, counter=1000):  # noqa: F811
    opened = shift_reports.open_report(
        supervisor, {"section": "IM-MLD", "shift": "G", "day": day.isoformat()}
    )
    counters = {"start_counter": str(counter), "end_counter": str(counter + 500)}
    return shift_reports.save(
        supervisor,
        opened,
        {"runs": [run(order, material_lot="P1", **counters)], "materials": materials},
    )


def test_100_kg_against_one_25_kg_bag_is_refused(weighed_bags, supervisor, released):  # noqa: F811
    with pytest.raises(ShiftReportError, match="Bag P1 has only 25 kg, but 100 kg"):
        shift(supervisor, released, [{"kind": "issue", "lot_no": "P1", "quantity": "100"}])
    with pytest.raises(ShiftReportError, match="Supplier lot SL-77 has only 50 kg"):
        shift(supervisor, released, [{"kind": "issue", "lot_no": "SL-77", "quantity": "60"}])


def test_each_bag_named_or_the_suppliers_lot_is_accepted(weighed_bags, supervisor, released):  # noqa: F811
    saved = shift(
        supervisor,
        released,
        [
            {"kind": "issue", "lot_no": "P1", "quantity": "25"},
            {"kind": "issue", "lot_no": "P2", "quantity": "25"},
            {"kind": "issue", "lot_no": "P2", "quantity": "5"},
            {"kind": "return", "lot_no": "P2", "quantity": "5"},
        ],
    )
    assert saved.materials.count() == 4


def test_a_bag_used_on_an_earlier_report_has_less_left(weighed_bags, supervisor, released, clock):  # noqa: F811
    yesterday = TODAY - timedelta(days=1)
    clock["now"] = at(10, day=yesterday)
    shift(supervisor, released, [{"kind": "issue", "lot_no": "P1", "quantity": "20"}], yesterday)
    clock["now"] = at(10)
    with pytest.raises(ShiftReportError, match="Bag P1 has only 5 kg left, but 10 kg"):
        shift(
            supervisor,
            released,
            [{"kind": "issue", "lot_no": "P1", "quantity": "10"}],
            counter=2000,
        )


# --- 5: before any statement, the deposits and cheques in the books are listed ------------------


def test_uncleared_items_are_listed_before_a_statement_is_imported(accountant, bank):  # noqa: F811
    deposit = book(accountant, day(4), D("118760.14"), "DP26120001", "Deposit")
    cheque = book(accountant, day(6), -235410, "100002", "Cheque 100002")
    figures = reconcile.summary(bank, END)
    assert figures["bank_balance"] is None
    assert [i.entry for i in figures["unpresented"]] == [deposit, cheque]
    assert figures["unpresented_total"] == D("-116649.86")
    body = as_user(accountant).get(f"/api/v1/reconciliation/?account={bank.pk}&period_end={END}")
    assert body.status_code == 200, body.content
    assert body.json()["unpresented_total"] == "-116649.86"


# --- 8: Flash is a moulding reject reason -----------------------------------------------------


def test_flash_is_a_moulding_reject_reason(report, supervisor):  # noqa: F811
    body = shift_reports.payload(report, supervisor)
    assert "Flash" in [r["name"] for r in body["options"]["reject_reasons"]]


# --- 3: a costing material names the stock item it is bought as (owner, 18 Dec 2026) --------


def test_the_costing_material_shows_the_last_price_paid_for_its_stock_item(accountant, po):
    resin = costing_rates.create_material(
        accountant,
        {"code": "PP-C", "name": "Polypropylene", "kind": "resin", "stock_item": "pp-h-white"},
    )
    costing_rates.add_material_rate(accountant, resin, effective_from=TODAY, rate="520")
    assert resin.stock_item.code == "PP-H-WHITE"
    paid = costing_rates.last_paid(resin, D("520"))
    assert (paid["price"], paid["order"], paid["gap_pct"], paid["far"]) == (
        "420.00",
        po.label,
        "23.8",
        True,
    )
    assert costing_rates.last_paid(resin, D("440"))["far"] is False
    body = as_user(accountant).get("/api/v1/costing/materials/").json()
    row = next(m for m in body if m["code"] == "PP-C")
    assert row["stock_item"] == "PP-H-WHITE"
    assert row["last_paid"]["price"] == "420.00" and row["last_paid"]["far"] is True
    # Unlinked: nothing to compare with.
    changed = as_user(accountant).patch(
        f"/api/v1/costing/materials/{resin.pk}/", {"stock_item": ""}, format="json"
    )
    assert changed.status_code == 200 and changed.json()["last_paid"] is None


def test_only_a_stock_item_kept_in_kg_can_be_linked(accountant, buyer):
    items.create_item(buyer, {"code": "BAG-25", "name": "Resin bag", "category": "packing"})
    with pytest.raises(MastersError, match="counted in pcs"):
        costing_rates.create_material(
            accountant, {"code": "PP-X", "name": "PP", "kind": "resin", "stock_item": "BAG-25"}
        )
    with pytest.raises(MastersError, match="no stock item NOPE"):
        costing_rates.create_material(
            accountant, {"code": "PP-X", "name": "PP", "kind": "resin", "stock_item": "NOPE"}
        )
