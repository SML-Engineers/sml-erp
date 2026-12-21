"""Retest 20-21 Dec 2026 (new PC, second order): problems fixed in this round."""

from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.db.models import Sum
from django.utils import timezone

from apps.banking import reconcile
from apps.banking.models import BankReconciliation
from apps.banking.services import BankingError
from apps.inventory import issues, items, receipts
from apps.inventory.issues import IssueLine
from apps.inventory.models import StockMovement
from apps.inventory.stock import StockError
from apps.production import oee, orders, plan
from apps.production.models import ProductionOrder
from apps.purchasing import orders as purchase_orders
from apps.purchasing.models import PurchaseOrder

from .test_bank_statements import bank  # noqa: F401
from .test_goods_receipts import buyer, director, receive  # noqa: F401
from .test_goods_receipts import po as gr_po  # noqa: F401
from .test_goods_receipts import stores as gr_stores  # noqa: F401
from .test_oee import week  # noqa: F401
from .test_production_orders import (  # noqa: F401
    cap,
    for_stock,
    manager,
    need,
    planner,
    stock,
)
from .test_shift_reports import at, clock, press, supervisor  # noqa: F401
from .test_stock_operations import accountant, main, section, stores  # noqa: F401

pytestmark = pytest.mark.django_db
TODAY = timezone.localdate()


# --- Polybags in whole pieces ---------------------------------------------------------------


def test_an_order_needs_whole_polybags(planner, cap):  # noqa: F811
    # 15,700 caps at a bag per 1,000: 16 bags, not 15.7.
    order = orders.release(planner, for_stock(planner, "15700"))
    assert need(order)["BAG-1K"]["required"] == D("16")


@pytest.fixture
def bags(accountant):  # noqa: F811
    bag = items.create_item(
        accountant,
        {"code": "BAG-1K", "name": "Polybag", "category": "packing", "unit": "pcs"},
    )
    StockMovement.objects.create(
        item=bag,
        store=main(),
        division=main().division,
        lot_no="",
        kind="opening",
        movement_date=TODAY,
        quantity=D("500"),
        value=D("12500.00"),
        created_by=accountant,
    )
    return bag


def test_polybags_are_never_issued_in_fractions(stores, bags):  # noqa: F811
    with pytest.raises(StockError, match="counted in whole pcs.*not 15.7"):
        issues.issue(
            stores,
            store=main(),
            issue_date=TODAY,
            section=section(),
            purpose="Packing",
            lines=[IssueLine(bags, "15.7")],
        )
    issues.issue(
        stores,
        store=main(),
        issue_date=TODAY,
        section=section(),
        purpose="Packing",
        lines=[IssueLine(bags, "16")],
    )
    left = StockMovement.objects.filter(item=bags).aggregate(q=Sum("quantity"))["q"]
    assert left == D("484")


# --- Machine OEE: only shifts worked or planned, never future days --------------------------


def test_oee_counts_only_worked_or_planned_shifts_up_to_today(
    clock,  # noqa: F811
    planner,  # noqa: F811
    manager,  # noqa: F811
    week,  # noqa: F811
):
    tomorrow = TODAY + timedelta(days=1)
    order = ProductionOrder.objects.get()
    plan.add(
        planner,
        {"day": tomorrow.isoformat(), "shift": "G", "machine": "IMM-120", "order": order.pk},
    )
    # Tomorrow is planned but has not come: not counted, so OEE is not dragged down.
    found = {m["machine"]: m for m in oee.report(manager, TODAY, tomorrow)["machines"]}
    assert [d["day"] for d in found["IMM-120"]["days"]] == [TODAY]
    assert found["IMM-250"]["oee"] == "82.5"
    # Two days later, the planned shift passed with no report: lost on IMM-120 only.
    clock["now"] = at(10, day=TODAY + timedelta(days=2))
    found = {m["machine"]: m for m in oee.report(manager, TODAY, tomorrow)["machines"]}
    assert [d["day"] for d in found["IMM-120"]["days"]] == [TODAY, tomorrow]
    assert found["IMM-120"]["planned_h"] == "16.00"
    assert [d["day"] for d in found["IMM-250"]["days"]] == [TODAY]
    assert found["IMM-250"]["oee"] == "82.5"


# --- A PO received within the weighing tolerance is received in full ------------------------


def test_a_po_short_by_less_than_the_weighing_tolerance_is_received(gr_po, gr_stores):  # noqa: F811
    # 300 kg ordered, 298.5 arrived (0.5% short); 1,000 kg ordered, 995.01 arrived (0.499%).
    grn = receive(gr_stores, gr_po, ("298.5", "0"), ("995.01", "0"))
    receipts.confirm(gr_stores, grn)
    gr_po.refresh_from_db()
    assert gr_po.status == PurchaseOrder.Status.RECEIVED


def test_a_po_further_short_stays_partly_received(gr_po, gr_stores, buyer):  # noqa: F811
    grn = receive(gr_stores, gr_po, ("298.4", "0"), ("1000", "0"))  # 0.53% short
    receipts.confirm(gr_stores, grn)
    gr_po.refresh_from_db()
    assert gr_po.status == PurchaseOrder.Status.PARTLY_RECEIVED
    # The buyer can still close it short.
    assert purchase_orders.can_close(buyer, gr_po)


# --- Bank reconciliation: no month is locked without a statement ----------------------------


def test_a_month_with_no_statement_cannot_be_finished(accountant, bank):  # noqa: F811
    end = reconcile.month_end(TODAY.replace(day=1) - timedelta(days=1))
    assert reconcile.summary(bank, end)["difference"] is None
    with pytest.raises(BankingError, match="no imported statement"):
        reconcile.finish(accountant, bank, end)
    assert not BankReconciliation.objects.exists()
