# ruff: noqa: F811 - fixtures imported from other test modules are used by name
"""The company snapshot (owner, 25 Dec 2026): a tab for each part of the business, each with
its own rights, and figures that agree with the reports they open."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounting import snapshot
from apps.core.models import AccessOverride
from apps.payroll.models import Employee

from . import test_receivables as ar
from .test_access import as_user, person
from .test_journal import acc, cost, div, sale
from .test_receivables import (  # noqa: F401
    accountant,
    bank,
    cashier,
    director,
    executive,
    memory_storage,
    order,
    overdue,
    setup,
    stores,
)

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
D = Decimal
URL = "/api/v1/snapshot/"


# --- Dates -------------------------------------------------------------------------------------


def test_the_same_point_of_an_earlier_year():
    this = date(2026, 4, 1)
    assert snapshot.same_day_in(date(2025, 4, 1), this, date(2026, 12, 25)) == date(2025, 12, 25)
    # A leap day moves to the last day of February.
    assert snapshot.same_day_in(date(2023, 1, 1), date(2024, 1, 1), date(2024, 2, 29)) == date(
        2023, 2, 28
    )
    assert snapshot.add_months(date(2026, 11, 1), 3) == date(2027, 2, 1)
    assert snapshot.month_end(date(2027, 2, 1)) == date(2027, 2, 28)


# --- Who sees which tab ------------------------------------------------------------------------


def given_snapshot(user):
    """The Admin gives this person the Company snapshot (owner, 26 Dec 2026: selected
    people only; at the start the Director and the Accountant)."""
    AccessOverride.objects.create(
        user=user, action="report_snapshot", effect="grant", reason="test", created_by=user
    )
    user.__dict__.pop("_effective_access", None)
    return user


def test_only_the_director_and_the_accountant_see_the_snapshot_at_the_start():
    for role, sees in (("director", True), ("accountant", True), ("clerk", False)):
        api = as_user(person(f"{role}-s@sml.lk", role, all_divisions=True))
        assert (api.get(URL).status_code == 200) is sees, role
    for role in ("sales_manager", "hr_payroll_officer", "auditor", "production_manager"):
        user = person(f"{role}-s@sml.lk", role, all_divisions=True)
        assert as_user(user).get(URL).status_code == 403, role
        assert as_user(given_snapshot(user)).get(URL).status_code == 200, role


def test_each_person_sees_only_the_tabs_of_their_work():
    tabs = {
        role: as_user(given_snapshot(person(f"{role}-x@sml.lk", role, all_divisions=True)))
        .get(URL)
        .json()["tabs"]
        for role in ("accountant", "director", "clerk", "hr_payroll_officer", "store_supervisor")
    }
    assert {"money", "customers", "suppliers"} <= set(tabs["accountant"])
    assert "people" not in tabs["accountant"]
    assert set(tabs["director"]) == set(snapshot.TABS)
    assert "money" not in tabs["clerk"]
    assert tabs["hr_payroll_officer"] == ["people"]
    assert "purchasing" in tabs["store_supervisor"] and "money" not in tabs["store_supervisor"]


def test_a_tab_the_person_may_not_see_is_refused_on_the_server():
    clerk = as_user(person("clerk@sml.lk", "clerk", all_divisions=True))
    assert clerk.get(URL + "money/").status_code == 403
    hr = as_user(person("hr@sml.lk", "hr_payroll_officer", all_divisions=True))
    assert hr.get(URL + "customers/").status_code == 403
    assert hr.get(URL + "customer/?customer=1").status_code == 403
    assert hr.get("/api/v1/snapshot-customers/?q=a").status_code == 403
    assert hr.get(URL + "nonsense/").status_code == 403


def test_divisions_are_kept_to_the_person_s_own(accountant):
    assert as_user(accountant).get(URL + "money/?division=XX").status_code == 400
    moulding = given_snapshot(person("im@sml.lk", "sales_manager", divisions=["IM"]))
    body = as_user(moulding).get(URL).json()
    assert body["company"] is False and [d["code"] for d in body["divisions"]] == ["IM"]
    # Not allowed the whole company: the tab opens on their own division.
    assert as_user(moulding).get(URL + "sales/").json()["division"] == "IM"
    assert as_user(moulding).get(URL + "sales/?division=WS").status_code == 400


# --- Money -------------------------------------------------------------------------------------


def test_money_by_month_by_year_and_by_cost_group(accountant):
    sale(accountant, "1000.00", "WS")
    cost(accountant, "400.00", "WS")
    sale(accountant, "500.00", "IM")
    year_start = snapshot.year_of(TODAY).start
    last_year = snapshot.year_back(snapshot.year_of(TODAY), 1)
    # Last year: 2,000 of sales by this point of the year, and 3,000 more after it.
    same = snapshot.same_day_in(last_year.start, year_start, TODAY)
    sale(accountant, "2000.00", "WS", on=same)
    if same < last_year.end:
        sale(accountant, "3000.00", "WS", on=last_year.end)

    body = as_user(accountant).get(URL + "money/").json()
    index = (TODAY.year - year_start.year) * 12 + TODAY.month - year_start.month
    month = body["trend"]["months"][index]
    assert month["month"] == TODAY.strftime("%Y-%m")
    assert (month["income"], month["costs"], month["profit"]) == ("1500.00", "400.00", "1100.00")
    # Months still to come have no figures, so the chart does not draw them as nil.
    if TODAY.month != snapshot.add_months(year_start, 11).month:
        assert body["trend"]["months"][-1]["income"] is None

    years = body["years"]
    assert len(years) == 6 and years[-1]["current"] is True
    assert years[-1]["income"] == years[-1]["income_same_period"] == "1500.00"
    before = years[-2]
    assert before["income_same_period"] == "2000.00"
    assert before["income"] == ("5000.00" if same < last_year.end else "2000.00")
    assert body["headline"]["income_same_period_last_year"] == "2000.00"
    assert body["headline"]["income_change_pct"] == "-25.0"

    groups = body["cost_groups"]
    assert groups["total"] == "400.00"
    assert [g["amount"] for g in groups["groups"]] == ["400.00"]

    ws = as_user(accountant).get(URL + "money/?division=WS").json()
    assert ws["headline"]["income_year"] == "1000.00"
    last = as_user(accountant).get(URL + "money/?year=last").json()
    assert last["trend"]["label"] == last_year.label and last["trend"]["last_year"] is True


def test_the_balances_to_watch(accountant):
    sale(accountant, "1000.00", "WS")
    body = as_user(accountant).get(URL + "money/").json()
    kinds = {b["kind"]: b for b in body["balances"]}
    assert kinds["receivables"]["amount"] == "0.00" and kinds["payables"]["amount"] == "0.00"
    assert "undeposited_funds" in kinds and "loans" in kinds
    # A division has no company-wide VAT or loans.
    ws = {b["kind"] for b in as_user(accountant).get(URL + "money/?division=WS").json()["balances"]}
    assert "loans" not in ws and "vat_payable" not in ws
    assert acc("1010")  # the cash account the sale went to exists


# --- Customers ---------------------------------------------------------------------------------


def test_customers_who_owe_money_by_age(overdue, accountant):
    invoice = overdue
    body = as_user(accountant).get(URL + "customers/").json()
    total = ar.money(invoice.total_lkr)
    assert body["headline"]["open_lkr"] == total
    assert body["headline"]["overdue_lkr"] == total and body["headline"]["overdue_count"] == 1
    owing = body["owing"][0]
    assert owing["customer_id"] == invoice.customer_id and owing["days_overdue"] == 15
    assert body["aging"]["d30"] == total and body["aging"]["current"] == "0.00"
    overdue = next(r for r in body["to_act"] if r["link"] == "/receivables")
    assert overdue["count"] == 1 and overdue["amount"] == total
    assert body["top"]["rows"][0]["customer_id"] == invoice.customer_id
    # Nothing paid yet: no average days to pay.
    assert body["headline"]["average_days"] is None


def test_paying_moves_the_invoice_to_paid_and_counts_days_to_pay(
    overdue, cashier, accountant, bank
):
    invoice = overdue
    ar.pay(cashier, accountant, bank, invoice, invoice.total_amount)
    body = as_user(accountant).get(URL + "customers/").json()
    assert body["headline"]["open_lkr"] == "0.00" and body["owing"] == []
    # Paid 45 days after the invoice, 15 after it was due.
    assert (body["headline"]["average_days"], body["headline"]["average_late"]) == ("45.0", "15.0")
    if invoice.invoice_date >= snapshot.year_of(TODAY).start:
        assert body["invoices"]["unpaid_lkr"] == "0.00"
        assert body["invoices"]["paid_lkr"] == ar.money(invoice.total_lkr)
    assert body["recent_receipts"][0]["amount_lkr"] == ar.money(invoice.total_lkr)


def test_one_customer(overdue, accountant):
    invoice = overdue
    customer = invoice.customer
    body = as_user(accountant).get(f"{URL}customer/?customer={customer.pk}").json()
    assert body["customer"]["code"] == customer.code
    assert body["since"] == invoice.invoice_date.isoformat()
    assert body["open_lkr"] == body["overdue_lkr"] == ar.money(invoice.total_lkr)
    assert body["recent_invoices"][0]["id"] == invoice.pk and body["recent_invoices"][0]["overdue"]
    assert body["best_products"][0]["quantity"] == "20"
    # All 50 shafts are delivered, so the order is no longer open.
    assert body["open_orders"]["count"] == 0
    assert as_user(accountant).get(f"{URL}customer/").status_code == 400
    assert as_user(accountant).get(f"{URL}customer/?customer=999999").status_code == 400
    found = as_user(accountant).get(f"/api/v1/snapshot-customers/?q={customer.code}").json()
    assert found[0]["id"] == customer.pk


# --- Suppliers, sales, purchasing, production, people ------------------------------------------


def test_the_other_tabs_open_with_nothing_entered_yet(director):
    director = as_user(director)
    suppliers = director.get(URL + "suppliers/").json()
    assert suppliers["headline"]["open"] == "0.00"
    assert [v["label"] for v in suppliers["vouchers"]][1] == "Waiting for the Director"
    sales = director.get(URL + "sales/").json()
    assert len(sales["months"]) == 12 and sales["headline"]["late_deliveries"] == 0
    purchasing = director.get(URL + "purchasing/").json()
    assert purchasing["low_stock"] == [] and "stock_value" in purchasing["headline"]
    production = director.get(URL + "production/").json()
    assert len(production["days"]) == 30 and production["total"]["good"] == "0"
    people = director.get(URL + "people/?division=WS").json()
    assert people["headline"]["working"] == 0 and len(people["payroll"]) == 12


def test_sales_by_month_and_product(overdue, director):
    director = as_user(director)
    body = director.get(URL + "sales/").json()
    invoice = overdue
    month = invoice.invoice_date.strftime("%Y-%m")
    shown = {m["month"]: m for m in body["months"]}
    if month in shown:
        assert shown[month]["this_year"] != "0.00"
        assert body["best_products"][0]["amount"] == shown[month]["this_year"]
    assert body["headline"]["open_orders"]["count"] == 0


def test_people_on_the_payroll():
    hr = given_snapshot(person("hr@sml.lk", "hr_payroll_officer", all_divisions=True))
    Employee.objects.create(
        number="E001",
        full_name="Test Person One",
        nic="199012345678",
        division=div("WS"),
        employment_type="permanent",
        join_date=TODAY - timedelta(days=30),
        created_by=hr,
    )
    body = as_user(hr).get(URL + "people/").json()
    assert body["headline"]["working"] == 1 and body["headline"]["joined_12m"] == 1
    assert body["by_type"] == [{"type": "permanent", "label": "Permanent", "count": 1}]
    assert body["by_division"] == [{"division": "WS", "count": 1}]
    assert as_user(hr).get(URL + "people/?division=IM").json()["headline"]["working"] == 0
