"""Retest round 6 (16 Dec 2026): one order end to end; the owner's answers A to H."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from apps.inventory import receipts
from apps.inventory.models import Item, ReceiptPackage
from apps.masters.models import Currency, Supplier
from apps.production import orders as production_orders
from apps.production import shift_approval, shift_reports
from apps.production.shift_reports import ShiftReportError
from apps.purchasing import orders as purchase_orders
from apps.purchasing import requests as pr
from apps.purchasing.orders import LineInput as POLine
from apps.sales import deliveries
from apps.sales.orders import lead_time_date
from apps.sales.services import SalesError

from .test_access import as_user, person
from .test_delivery_notes import executive, lines, memory_storage, order, stores  # noqa: F401
from .test_goods_receipts import buyer, director, im, po  # noqa: F401
from .test_production_orders import cap, for_stock, manager, planner  # noqa: F401
from .test_shift_approval import put_in
from .test_shift_reports import TODAY, clock, press, run, supervisor  # noqa: F401

pytestmark = pytest.mark.django_db
D = Decimal


# --- A and B: the shift takes what the supervisor reported, from the bags named -------------


@pytest.fixture
def released(clock, planner, manager, cap, supervisor, press):  # noqa: F811
    for code in ("PP-H", "MB-BLK", "BAG-1K"):
        Item.objects.filter(code=code).update(is_stock=True)
    put_in("PP-H", "100", "50000", "L1", planner)  # the oldest lot, LKR 500 a kg
    put_in("PP-H", "12", "6000", "B1", planner)
    put_in("PP-H", "10", "5000", "B2", planner)
    put_in("MB-BLK", "10", "15000", "M1", planner)
    put_in("BAG-1K", "100", "2000", "K1", planner)
    from apps.accounting.models import Account

    Item.objects.filter(category="raw_material").update(
        inventory_account=Account.objects.get(name="Raw materials")
    )
    Item.objects.filter(code__in=["CAP-28", "BAG-1K"]).update(
        inventory_account=Account.objects.get(name="Finished goods")
    )
    return production_orders.release(planner, for_stock(planner))


def approve_with(supervisor, manager, order, materials, material_lot="L1"):  # noqa: F811
    report = shift_reports.open_report(
        supervisor, {"section": "IM-MLD", "shift": "G", "day": TODAY.isoformat()}
    )
    shift_reports.save(
        supervisor,
        report,
        {"runs": [run(order, material_lot=material_lot)], "materials": materials},
    )
    shift_reports.submit(supervisor, report)
    shift_approval.decide(manager, report, "approve")
    report.refresh_from_db()
    return report


def taken(report, code):
    return {x.lot_no: x.quantity for x in report.stock_issue.lines.filter(item__code=code)}


def test_resin_leaves_stock_as_reported_from_the_bags_named(released, supervisor, manager):  # noqa: F811
    # The BOM says 18 kg for the 4,000 caps moulded; the supervisor reported 12 + 10 kg issued
    # from bags B1 and B2, and 2 kg returned: 20 kg used.
    report = approve_with(
        supervisor,
        manager,
        released,
        [
            {"kind": "issue", "lot_no": "B1", "quantity": "12"},
            {"kind": "issue", "lot_no": "B2", "quantity": "10"},
            {"kind": "return", "lot_no": "B2", "quantity": "2"},
        ],
    )
    assert taken(report, "PP-H") == {"B1": D("12"), "B2": D("8")}
    # Masterbatch and bags were not reported: still the standard.
    assert taken(report, "MB-BLK") == {"M1": D("0.36")}
    used = shift_approval.used_by_orders({released.pk})
    assert used[(released.pk, Item.objects.get(code="PP-H").pk)] == D("20")
    # The material-against-standard figures still compare with the BOM's 18 kg.
    standard = shift_approval._needs(report)
    assert sum(q for rows in standard.values() for i, _, q, _ in rows if i.code == "PP-H") == D(
        "18"
    )


def test_without_material_lines_the_standard_is_taken_as_before(released, supervisor, manager):  # noqa: F811
    report = approve_with(supervisor, manager, released, [])
    assert taken(report, "PP-H") == {"L1": D("18")}


@pytest.fixture
def supplier_bags(released, planner):  # noqa: F811
    """Two bags of PP-H received with the supplier's lot SL-77 printed on them."""
    officer = person("buyer6@sml.lk", "purchasing_officer", all_divisions=True)
    boss = person("director6@sml.lk", "director", all_divisions=True)
    keeper = person("stores6@sml.lk", "store_supervisor", divisions=("IM",))
    vendor = Supplier.objects.create(
        code="S0066", name="Resin supplier", currency=Currency.objects.get(code="LKR")
    )
    resin = Item.objects.get(code="PP-H")
    made = purchase_orders.create(
        officer,
        supplier=vendor,
        division=im(),
        delivery_date=TODAY + timedelta(days=3),
        lines=[POLine(resin, "50", "500")],
    )
    purchase_orders.submit(officer, made)
    purchase_orders.approve(boss, made)
    grn = receipts.create(keeper, made)
    line = grn.lines.get()
    for n, lot in enumerate(("P1", "P2"), start=1):
        ReceiptPackage.objects.create(line=line, package_no=n, lot_no=lot, supplier_lot="SL-77")
        put_in("PP-H", "25", "12500", lot, planner)
    return ["P1", "P2"]


def test_the_supervisor_may_give_the_suppliers_lot(supplier_bags, supervisor, manager, released):  # noqa: F811
    report = approve_with(
        supervisor,
        manager,
        released,
        [{"kind": "issue", "lot_no": "sl-77", "quantity": "30"}],
        material_lot="SL-77",
    )
    assert list(report.materials.values_list("lot_no", flat=True)) == ["SL-77"]
    assert taken(report, "PP-H") == {"P1": D("25"), "P2": D("5")}


def test_an_unknown_lot_is_still_refused(released, supervisor):  # noqa: F811
    report = shift_reports.open_report(
        supervisor, {"section": "IM-MLD", "shift": "G", "day": TODAY.isoformat()}
    )
    with pytest.raises(ShiftReportError, match="supplier's lot printed on the bag"):
        shift_reports.save(
            supervisor,
            report,
            {"runs": [run(released, material_lot="NOPE-1")]},
        )


# --- C: weighed goods a little over need no Director -----------------------------------------


# --- Last price paid on a purchase request ----------------------------------------------------


def test_the_request_shows_the_last_price_paid_to_any_supplier(po, director):  # noqa: F811
    planner6 = person("planner6@sml.lk", "production_planner", all_divisions=True)
    resin = Item.objects.get(code="PP-H-WHITE")
    request = pr.create(planner6, division=im(), lines=[pr.LineInput(resin, "100")])
    body = as_user(director).get(f"/api/v1/purchase-requests/{request.pk}/").json()
    line = body["lines"][0]
    assert (line["last_price"], line["last_price_supplier"]) == ("420.00", "SDD Polymer")


# --- D: the stores issue delivery notes, not Sales ---------------------------------------------


def test_sales_makes_the_note_and_the_stores_issue_it(order, executive, stores):  # noqa: F811
    note = deliveries.create(executive, order, lines=lines(order, "1000"))
    assert deliveries.can_issue(executive, note) is False
    with pytest.raises(SalesError, match="stores issue a delivery note"):
        deliveries.issue(executive, note)
    body = as_user(stores).get(f"/api/v1/delivery-notes/{note.pk}/").json()
    assert body["can_issue"] is True and body["can_edit"] is False
    assert deliveries.issue(stores, note).status == "issued"


# --- G: the Admin does not see vouchers ----------------------------------------------------------


def test_the_admin_does_not_see_vouchers():
    admin = person("admin6@sml.lk", "system_admin", all_divisions=True)
    assert as_user(admin).get("/api/v1/vouchers/").status_code == 403


# --- Small: the sales order's delivery date follows the quotation's lead time -----------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("3 weeks", date(2026, 12, 21)),
        ("14 days", date(2026, 12, 14)),
        ("10 working days", date(2026, 12, 14)),
        ("2 months", date(2027, 1, 30)),
        ("ex stock", date(2026, 11, 30)),
        ("", date(2026, 11, 30)),
    ],
)
def test_the_lead_time_gives_the_delivery_date(text, expected):
    assert lead_time_date(text, date(2026, 11, 30)) == expected
