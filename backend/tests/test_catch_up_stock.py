# ruff: noqa: F811 - fixtures of test_journal and test_opening_stock are imported by name
"""Catch-up (owner, 26 Dec 2026; backlog P2-30, part 5): when the books are brought up from the
audited accounts, the opening balances keep the audited stock in the stock accounts, and the
go-live count sets the stock accounts to the counted value, the difference going to Stock
adjustments per division."""

from datetime import date
from decimal import Decimal

import pytest
from django.db.models import Sum

from apps.accounting import catchup, journal
from apps.accounting import quickbooks as qb
from apps.accounting import services as accounting
from apps.accounting.models import Account, DetailType, JournalLine
from apps.core.models import Division
from apps.inventory import opening

from .test_journal import acc, accountant, director  # noqa: F401
from .test_opening_stock import cutter, load, resin  # noqa: F401
from .test_quickbooks_migration import book, role

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def period(director):
    return catchup.open_(director, date(2026, 4, 1), date(2027, 3, 31))


def balance(number, division=None):
    lines = JournalLine.objects.filter(account__number=number)
    if division != "all":
        lines = lines.filter(division__code=division) if division else lines.filter(division=None)
    total = lines.aggregate(d=Sum("debit"), c=Sum("credit"))
    return (total["d"] or 0) - (total["c"] or 0)


def audited_tb(stock_account):
    return book(
        [
            ["", "Mar 31, 26"],
            ["", "", "Debit", "", "Credit"],
            ["", f"1010 · {acc('1010').name}", 500000, None, None],
            ["", stock_account.name, 600000, None, None],
            ["", role("retained_earnings").name, None, None, 1100000],
        ]
    )


def inventory_asset(accountant):
    return accounting.create_account(
        accountant,
        name="Inventory Asset",
        number="1250",
        account_type="other_current_asset",
        detail_type=DetailType.objects.get(account_type="other_current_asset", name="Inventory"),
    )


def test_the_audited_stock_stays_in_the_stock_account_when_catching_up(accountant, director):
    stock = inventory_asset(accountant)
    content = audited_tb(stock)
    # Without a catch-up period the stock goes against Opening balance equity (the count
    # posts it).
    lines = qb.check(trial_balance=content)["lines"]
    assert stock not in {x["account"] for x in lines}
    catchup.open_(director, date(2026, 4, 1), date(2027, 3, 31))
    lines = qb.check(trial_balance=content)["lines"]
    assert [(x["debit"], x["credit"]) for x in lines if x["account"] == stock] == [
        (D("600000"), D("0"))
    ]
    assert role("opening_balance_equity") not in {x["account"] for x in lines}


def test_balances_dated_another_day_are_not_the_catch_up_start(accountant, director):
    catchup.open_(director, date(2026, 5, 1), date(2027, 3, 31))
    stock = inventory_asset(accountant)
    lines = qb.check(trial_balance=audited_tb(stock))["lines"]
    assert stock not in {x["account"] for x in lines}


def test_the_go_live_count_sets_the_stock_accounts_to_the_counted_value(
    accountant, director, resin, cutter, period
):
    ws = Division.objects.get(code="WS")
    equity = role("opening_balance_equity")
    # The audited stock (no division) and some stock coded to the Workshop during the year.
    journal.post(
        accountant,
        entry_date=date(2026, 3, 31),
        narration="Opening balances",
        lines=[
            journal.Line(account=acc("1210"), debit=D("600000")),
            journal.Line(account=equity, credit=D("600000")),
        ],
    )
    journal.post(
        accountant,
        entry_date=date(2026, 6, 30),
        narration="Inserts bought",
        lines=[
            journal.Line(account=acc("1240"), debit=D("10000"), division=ws),
            journal.Line(account=equity, credit=D("10000")),
        ],
    )
    made = opening.submit(accountant, load(accountant)[0])
    made = opening.approve(director, made, "Counted on 31 March")
    made.refresh_from_db()
    assert made.status == "posted"
    # The count: resin 525,210.00 in IM (account 1210), inserts 74,000.00 in WS (1240).
    assert balance("1210", "IM") == D("525210.00") and balance("1210") == 0
    assert balance("1240", "WS") == D("74000.00")
    adjustments = Account.objects.get(system_role="stock_adjustment").number
    # IM: 600,000 shared to it, counted 525,210: 74,790 less stock is a cost.
    assert balance(adjustments, "IM") == D("74790.00")
    # WS: 10,000 in the books, 74,000 counted: 64,000 more stock.
    assert balance(adjustments, "WS") == D("-64000.00")
    assert equity.number not in {x.account.number for x in made.journal_entry.lines.all()}
    assert balance("1210", "all") + balance("1240", "all") == D("599210.00")


def test_only_a_count_from_the_catch_up_start_meets_the_books(period):
    assert opening.after_catch_up(date(2026, 3, 31)) is False
    assert opening.after_catch_up(date(2027, 3, 31)) is True


def test_stock_shares_add_up_to_the_cent():
    ws, im = Division.objects.get(code="WS"), Division.objects.get(code="IM")
    shares = opening._shares(D("100.00"), {ws: D("1"), im: D("2")})
    assert sum(shares.values()) == D("100.00")
    assert shares[im] == D("66.67") and shares[ws] == D("33.33")


def test_accounts_of_the_detail_type_inventory_are_stock(accountant):
    assert inventory_asset(accountant).pk in opening.stock_accounts()
