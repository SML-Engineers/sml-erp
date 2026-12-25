# ruff: noqa: F811 - fixtures of other test modules are imported and used by name
"""More financial statements (owner, 25 Dec 2026): profit and loss with columns, changes in
equity, general ledger summary and adjusted trial balance."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounting import journal, statements
from apps.accounting.journal import Line
from apps.accounting.services import AccountingError

from .test_access import as_user, person
from .test_journal import acc, accountant, cost, div, sale  # noqa: F401

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
FIRST = TODAY.replace(day=1)
LAST_MONTH = (FIRST - timedelta(days=1)).replace(day=1)
D = Decimal


@pytest.fixture
def books(accountant):
    sale(accountant, "1000.00", "WS")
    cost(accountant, "400.00", "WS")
    cost(accountant, "300.00", "IM", account="6210")
    sale(accountant, "500.00", "IM", on=LAST_MONTH)


def row(result, label):
    return next(r for r in result["rows"] if r["label"].endswith(label) or r["label"] == label)


def test_columns_by_month(books):
    result = statements.profit_and_loss_columns(LAST_MONTH, TODAY, "month")
    keys = [c["key"] for c in result["columns"]]
    assert keys == ["c0", "c1", "total"]
    profit = row(result, "Profit (loss)")
    assert (profit["c0"], profit["c1"], profit["total"]) == ("500.00", "300.00", "800.00")
    income = row(result, "Total income")
    assert income["c1_pct"] == "100.0"
    assert profit["c1_pct"] == "30.0"


def test_columns_by_quarter_follow_the_financial_year():
    columns = statements.pnl_columns(date(2026, 5, 10), date(2026, 12, 31), "quarter")
    assert [(c["from"], c["to"]) for c in columns] == [
        (date(2026, 5, 10), date(2026, 6, 30)),
        (date(2026, 7, 1), date(2026, 9, 30)),
        (date(2026, 10, 1), date(2026, 12, 31)),
    ]
    with pytest.raises(AccountingError, match="at most 24"):
        statements.pnl_columns(date(2020, 1, 1), date(2026, 12, 31), "month")


def test_columns_by_division(books):
    result = statements.profit_and_loss_columns(FIRST, TODAY, "division")
    keys = [c["key"] for c in result["columns"]]
    # Every income and expense line carries a division, so "No division" is left out.
    assert "WS" in keys and "IM" in keys and "none" not in keys and keys[-1] == "total"
    profit = row(result, "Profit (loss)")
    assert (profit["WS"], profit["IM"], profit["total"]) == ("600.00", "-300.00", "300.00")


def test_compared_with_the_period_before_and_last_year(books):
    result = statements.profit_and_loss_columns(FIRST, TODAY, "compare")
    assert [c["key"] for c in result["columns"]] == ["now", "before", "last_year"]
    before = result["columns"][1]
    if TODAY == statements._month_start(FIRST, 1) - timedelta(days=1):
        assert before["from"] == LAST_MONTH  # a whole month compares with the month before
    profit = row(result, "Profit (loss)")
    assert profit["now"] == "300.00"
    assert profit["now"] != profit["before"] or profit["before_change"] == "0.00"
    assert profit["last_year_change"] == "300.00"


def test_changes_in_equity(accountant, books):
    journal.post(
        accountant,
        entry_date=TODAY,
        narration="Capital paid in",
        lines=[
            Line(account=acc("1010"), debit=D("2000.00")),
            Line(account=acc("3000"), credit=D("2000.00")),
        ],
    )
    result = statements.equity_changes(FIRST, TODAY)
    capital = row(result, "Share capital")
    assert (capital["opening"], capital["other"], capital["closing"]) == (
        "0.00",
        "2000.00",
        "2000.00",
    )
    profit = row(result, "Profit not yet closed to retained earnings")
    assert (profit["opening"], profit["profit"], profit["closing"]) == (
        "500.00",
        "300.00",
        "800.00",
    )
    total = result["rows"][-1]
    assert total["closing"] == "2800.00"


def test_ledger_summary_and_adjusted_trial_balance(accountant, books):
    rows = statements.ledger_summary(FIRST, TODAY)
    cash = next(r for r in rows if r["account"].number == "1010")
    assert (cash["opening"], cash["debit"], cash["credit"], cash["closing"]) == (
        D("500.00"),
        D("1000.00"),
        D("700.00"),
        D("800.00"),
    )
    journal.post(
        accountant,
        entry_date=TODAY,
        narration="Accrual",
        source_type="manual_journal",
        lines=[
            Line(account=acc("6220"), debit=D("80.00"), division=div("WS")),
            Line(account=acc("1010"), credit=D("80.00")),
        ],
    )
    adjusted = statements.adjusted_trial_balance(FIRST, TODAY)
    repairs = next(r for r in adjusted if r["account"].number == "6220")
    assert (repairs["before_debit"], repairs["adjust_debit"], repairs["debit"]) == (
        D("400.00"),
        D("80.00"),
        D("480.00"),
    )


def test_through_the_api_with_exports(accountant, books):
    api = as_user(accountant)
    for url, extra in (
        ("/api/v1/reports/profit-and-loss/columns/", {"columns": "month", "percent": "1"}),
        ("/api/v1/reports/profit-and-loss/columns/", {"columns": "division"}),
        ("/api/v1/reports/profit-and-loss/columns/", {"columns": "compare"}),
        ("/api/v1/reports/equity-changes/", {}),
        ("/api/v1/reports/ledger-summary/", {}),
        ("/api/v1/reports/adjusted-trial-balance/", {}),
    ):
        params = {"from": LAST_MONTH.isoformat(), "to": TODAY.isoformat()} | extra
        got = api.get(url, params)
        assert got.status_code == 200, (url, got.data)
        for fmt in ("xlsx", "pdf"):
            assert api.get(url, params | {"export": fmt}).status_code == 200
    clerk = as_user(person("clerk@sml.lk", "clerk", all_divisions=True))
    assert clerk.get("/api/v1/reports/equity-changes/").status_code == 403


# --- Report packs ----------------------------------------------------------------------------

from django.core import mail  # noqa: E402

from apps.accounting import report_packs  # noqa: E402
from apps.accounting.models import ReportPack  # noqa: E402
from apps.accounting.report_builder import ReportError  # noqa: E402

from .test_quotation_pdf import mailbox, memory_storage  # noqa: E402, F401

PACK = {
    "name": "Month-end pack",
    "items": [
        {"report": "trial_balance", "options": {"compare": "month"}},
        {"report": "pnl_columns", "options": {"columns": "division"}},
        {"report": "equity_changes"},
        {"report": "vat_return"},
    ],
    "period": "this_month",
    "format": "xlsx",
    "note": "Please check before the board meeting.",
    "frequency": "monthly",
    "day_of_month": 1,
}


def test_a_pack_is_checked(accountant):
    director = person("director@sml.lk", "director", all_divisions=True)
    with pytest.raises(ReportError, match="at least one report"):
        report_packs.save(accountant, None, PACK | {"items": [], "recipients": [director.pk]})
    with pytest.raises(ReportError, match="cannot be"):
        report_packs.save(
            accountant,
            None,
            PACK
            | {
                "items": [{"report": "pnl_columns", "options": {"columns": "year"}}],
                "recipients": [director.pk],
            },
        )
    with pytest.raises(ReportError, match="period"):
        report_packs.save(accountant, None, PACK | {"period": "soon", "recipients": [director.pk]})
    pack = report_packs.save(accountant, None, PACK | {"recipients": [director.pk]})
    assert report_packs.describe(pack) == "Every month on day 1"
    with pytest.raises(ReportError, match="Only the person"):
        report_packs.save(director, pack, PACK | {"recipients": [director.pk]})


def test_each_person_gets_the_reports_their_access_allows(accountant, books, mailbox):
    director = person("director@sml.lk", "director", all_divisions=True)
    clerk = person("clerk@sml.lk", "clerk", all_divisions=True)
    report_packs.save(
        accountant, None, PACK | {"frequency": "daily", "recipients": [director.pk, clerk.pk]}
    )
    assert report_packs.send_due(TODAY) == 1
    (email,) = mail.outbox
    assert email.to == [director.email]
    names = [a[0] for a in email.attachments]
    assert names == [
        "Trial balance.xlsx",
        "Profit and loss with columns.xlsx",
        "Statement of changes in equity.xlsx",
        "VAT return.xlsx",
    ]
    assert email.body.startswith("Please check before the board meeting.")
    pack = ReportPack.objects.get()
    assert pack.last_sent_on == TODAY
    assert "Clerk: left out Trial balance" in pack.last_result
    assert report_packs.send_due(TODAY) == 0


def test_packs_through_the_api(accountant):
    director = person("director@sml.lk", "director", all_divisions=True)
    api = as_user(accountant)
    listed = api.get("/api/v1/report-packs/").json()
    assert any(r["key"] == "balance_sheet" for r in listed["reports"])
    made = api.post("/api/v1/report-packs/", PACK | {"recipients": [director.pk]}, format="json")
    assert made.status_code == 201, made.data
    assert made.data["item_labels"][0] == "Trial balance"
    assert as_user(director).delete(f"/api/v1/report-packs/{made.data['id']}/").status_code == 404
    assert api.delete(f"/api/v1/report-packs/{made.data['id']}/").status_code == 204
