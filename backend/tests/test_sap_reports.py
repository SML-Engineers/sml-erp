# ruff: noqa: F811 - fixtures of other test modules are imported and used by name
"""Reports from SAP's standard list (owner, 25 Dec 2026): stock on a past date (MB5B), stock
against requirements (MD04), capacity load (CM01), fixed asset balances (AR01), pay items by
month (wage type reporter), leave balances for everyone (absence quota), and purchase
requests and production orders in the report builder (ME5A, COOIS)."""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from apps.accounting import report_builder as rb
from apps.assets import services as assets
from apps.inventory.models import StockMovement, Store
from apps.masters import banking
from apps.payroll import leave, payroll
from apps.production import capacity, orders

from .test_access import as_user, may_download, person
from .test_attendance import upload
from .test_fixed_assets import (
    M1,
    M2,
    TODAY,
    accountant,  # noqa: F401
    buy,
    rate,
    the_director,
)
from .test_leave import staff, t
from .test_payroll import close_month, director, hr, kamal, present, working_days  # noqa: F401
from .test_production_orders import cap, for_stock, manager, planner, stock, storeman  # noqa: F401
from .test_production_plan import day_roster, entry, presses  # noqa: F401

pytestmark = pytest.mark.django_db


# --- Stock on a past date ------------------------------------------------------------------


def test_stock_on_a_past_date(planner, cap, storeman):
    stock("PP-H", "60", storeman)
    store = Store.objects.get(code="IM-MAIN")
    StockMovement.objects.create(
        item=orders.Item.objects.get(code="PP-H"),
        store=store,
        division=store.division,
        lot_no="L0",
        kind="opening",
        movement_date=TODAY - timedelta(days=10),
        quantity=D("25"),
        value=D("0"),
        created_by=storeman,
    )
    api = as_user(may_download(storeman))

    def on_hand(**params):
        rows = api.get("/api/v1/stock/", params).json()["rows"]
        return {r["item"]["code"]: D(r["quantity"]) for r in rows}

    assert on_hand()["PP-H"] == D("85")
    assert on_hand(as_at=str(TODAY - timedelta(days=5)))["PP-H"] == D("25")
    assert "PP-H" not in on_hand(as_at=str(TODAY - timedelta(days=30)))
    got = api.get("/api/v1/stock/", {"as_at": str(TODAY - timedelta(days=5)), "export": "pdf"})
    assert got.status_code == 200


# --- Stock against requirements ------------------------------------------------------------


def test_stock_against_what_released_orders_still_need(planner, cap, storeman):
    stock("PP-H", "60", storeman)
    stock("BAG-1K", "100", storeman)
    first = orders.release(planner, for_stock(planner))  # 47.25 kg PP, 10 bags
    second = orders.release(planner, for_stock(planner))
    for_stock(planner)  # a draft needs nothing yet
    api = as_user(may_download(planner))
    rows = {r["code"]: r for r in api.get("/api/v1/stock-requirements/").json()}
    pp = rows["PP-H"]
    assert (D(pp["on_hand"]), D(pp["needed"]), D(pp["balance"])) == (
        D("60"),
        D("94.5"),
        D("-34.5"),
    )
    assert pp["short"] is True
    assert [o["order"] for o in pp["orders"]] == [first.number, second.number]
    assert rows["BAG-1K"]["short"] is False and D(rows["BAG-1K"]["balance"]) == D("80")
    short = api.get("/api/v1/stock-requirements/", {"short": "1"}).json()
    assert "BAG-1K" not in {r["code"] for r in short} and "PP-H" in {r["code"] for r in short}
    assert api.get("/api/v1/stock-requirements/", {"export": "xlsx"}).status_code == 200
    hr = as_user(person("hr@sml.lk", "hr_payroll_officer", all_divisions=True))
    assert hr.get("/api/v1/stock-requirements/").status_code == 403


# --- Capacity load -------------------------------------------------------------------------


def test_capacity_load_per_machine_and_day(planner, cap, presses, day_roster):
    released = orders.release(planner, for_stock(planner))
    tomorrow = TODAY + timedelta(days=1)
    entry(planner, released, machine="IMM-250", minutes="240", day=tomorrow)
    entry(planner, released, machine="IMM-90", shift="N", minutes="100", day=tomorrow)
    api = as_user(may_download(planner))
    got = api.get("/api/v1/production-plan/capacity/", {"start": str(TODAY), "days": "3"})
    assert got.status_code == 200, got.json()
    rows = {r["machine"]: r for r in got.json()["rows"]}
    big = rows["IMM-250"]["days"][1]
    # The General shift is crewed: 480 working minutes; half of it planned.
    assert (big["planned"], big["available"], big["load"]) == (240, 480, "50")
    # The day's crewed minutes are the capacity, whichever shift the work is planned on.
    assert rows["IMM-90"]["days"][1]["load"] == "21"
    assert rows["IMM-90"]["days"][0]["load"] == "0"
    export = {"start": str(TODAY), "days": "3", "export": "pdf"}
    assert api.get("/api/v1/production-plan/capacity/", export).status_code == 200
    days = api.get("/api/v1/production-plan/capacity/", {"days": "40"})
    assert days.status_code == 400
    # Work planned on a day nobody is rostered is over capacity.
    assert (capacity._pct(100, 0), capacity._pct(0, 0), capacity._pct(0, 480)) == (
        "over",
        None,
        "0",
    )


# --- Fixed asset balances ------------------------------------------------------------------


def test_fixed_asset_balances_for_a_period(accountant):
    rate(accountant)
    buy(accountant)
    assets.post(accountant, assets.prepare(accountant, M1))
    api = as_user(accountant)
    url = "/api/v1/fixed-assets/balances/"
    since_bought = api.get(url, {"from": str(M1), "to": str(TODAY)}).json()["totals"]
    assert (since_bought["cost_start"], since_bought["additions"]) == ("0.00", "1200000.00")
    assert (since_bought["charge"], since_bought["book_end"]) == ("12000.00", "1188000.00")
    later = api.get(url, {"from": str(M2), "to": str(TODAY)}).json()
    (row,) = later["rows"]
    assert (row["cost_start"], row["dep_start"], row["charge"]) == (
        "1200000.00",
        "12000.00",
        "0.00",
    )
    assert later["classes"][0]["cost_end"] == "1200000.00"
    assert api.get(url, {"from": str(TODAY), "to": str(M1)}).status_code == 400
    assert api.get(url, {"export": "xlsx"}).status_code == 200
    sales = as_user(person("sales@sml.lk", "sales_executive", all_divisions=True))
    assert sales.get(url).status_code == 403


def test_a_sold_asset_leaves_the_balances(accountant):
    from apps.accounting import services as chart
    from apps.accounting.models import DetailType

    rate(accountant)
    lathe = buy(accountant)
    assets.post(accountant, assets.prepare(accountant, M1))
    bank = banking.create_account(
        accountant,
        code="com-cur",
        kind="current",
        name="Commercial Bank current",
        bank_name="Commercial Bank",
        account_number="1000234567",
        ledger_account=chart.create_account(
            accountant,
            name="Commercial Bank current",
            account_type="bank",
            detail_type=DetailType.objects.get(name="Current account"),
            number="1030",
        ).pk,
    )
    sold = assets.dispose(
        accountant,
        lathe,
        disposed_on=M2 + timedelta(days=4),
        proceeds="1150000",
        account=bank,
        reason="Sold",
    )
    assets.decide_disposal(the_director(), sold, "approve")
    totals = (
        as_user(accountant)
        .get("/api/v1/fixed-assets/balances/", {"from": str(M2), "to": str(TODAY)})
        .json()["totals"]
    )
    assert (totals["disposals"], totals["dep_disposed"]) == ("1200000.00", "12000.00")
    assert (totals["cost_end"], totals["dep_end"], totals["book_end"]) == ("0.00", "0.00", "0.00")


# --- Pay items and leave balances ----------------------------------------------------------


def test_pay_items_by_month(hr, director, kamal):
    upload(hr, present("E001", working_days()))
    close_month(hr, director, kamal)
    run = payroll.prepare(hr, "WS", "2026-10")
    payroll.submit(hr, run)
    params = {"from": "2026-01", "to": "2026-12"}
    api = as_user(may_download(hr))
    assert api.get("/api/v1/payroll-reports/pay-items/", params).json()["rows"] == []
    payroll.approve(director, run, "OK")
    got = api.get("/api/v1/payroll-reports/pay-items/", params).json()
    assert got["months"] == ["2026-10"]
    rows = {r["code"]: r for r in got["rows"]}
    assert rows["BASIC"]["months"]["2026-10"] == "60000.00"
    assert rows["EPF_EE"]["kind"] == "deduction"
    line = run.lines.get()
    assert rows["NET"]["total"] == f"{line.net:.2f}"
    assert [r["kind"] for r in got["rows"]][-2:] == ["total", "total"]
    export = params | {"export": "xlsx"}
    assert api.get("/api/v1/payroll-reports/pay-items/", export).status_code == 200
    accountant = as_user(person("acc@sml.lk", "accountant", all_divisions=True))
    assert accountant.get("/api/v1/payroll-reports/pay-items/", params).status_code == 200
    sales = as_user(person("sales@sml.lk", "sales_executive", all_divisions=True))
    assert sales.get("/api/v1/payroll-reports/pay-items/", params).status_code == 403


def test_leave_balances_for_everyone(hr):
    first = staff(hr, "2023-06-01", 1)
    staff(hr, "2023-06-01", 2)
    leave.grant_year(hr, 2025)
    leave.record(hr, first, t("ANNUAL"), "2025-03-03", "2025-03-08")  # 6 days
    api = as_user(may_download(hr))
    got = api.get("/api/v1/payroll-reports/leave-balances/", {"year": "2025"}).json()
    assert [k["code"] for k in got["kinds"]] == ["ANNUAL", "CASUAL"]
    rows = {r["number"]: r["leave"] for r in got["rows"]}
    assert rows["E001"]["ANNUAL"] == {
        "granted": "14.0",
        "taken": "6.0",
        "pending": "0.0",
        "available": "8.0",
    }
    assert rows["E002"]["ANNUAL"]["available"] == "14.0"
    # The same figures as each employee's own leave page.
    own = {b.leave_type.code: b.available for b in leave.balances(first, 2025)}
    assert D(rows["E001"]["CASUAL"]["available"]) == own["CASUAL"]
    export = {"year": "2025", "export": "pdf"}
    assert api.get("/api/v1/payroll-reports/leave-balances/", export).status_code == 200
    assert api.get("/api/v1/payroll-reports/leave-balances/", {"year": "x"}).status_code == 400
    accountant = as_user(person("acc@sml.lk", "accountant", all_divisions=True))
    assert accountant.get("/api/v1/payroll-reports/leave-balances/").status_code == 403


# --- Report builder ------------------------------------------------------------------------


def test_purchase_requests_and_production_orders_in_the_report_builder(planner, cap):
    boss = person("boss@sml.lk", "director", all_divisions=True)
    released = orders.release(planner, for_stock(planner))
    result = rb.run(
        planner,
        rb.parse(
            planner,
            {
                "source": "production_orders",
                "columns": ["number", "status", "quantity", "made", "to_make"],
                "filters": [{"field": "status", "op": "equals", "value": "released"}],
            },
        ),
    )
    cells = [r["cells"] for r in result["rows"] if r["kind"] == "line"]
    assert cells and cells[0]["number"] == released.number
    assert D(str(cells[0]["to_make"]).replace(",", "")) == D("10000")
    names = {p["name"] for p in rb.PRESETS}
    assert {
        "Purchase orders this year, by item",
        "Purchase orders this year, by supplier",
        "Purchase requests not yet ordered",
        "Production orders still to make",
    } <= names
    for preset in rb.PRESETS[-4:]:
        user = planner if "Production" in preset["name"] else boss
        rb.run(user, rb.parse(user, preset["definition"]))
