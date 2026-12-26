"""Catch-up (owner, 26 Dec 2026; backlog P2-30, part 3): vouchers for bills of the catch-up
months are dated and numbered on their own day, need no "old invoice" confirmation, still go
through all three approvals, and are owed (and paid) in their own month."""

from datetime import date
from decimal import Decimal

import pytest

from apps.accounting import catchup
from apps.accounting.models import Account
from apps.core.models import Division
from apps.masters.models import Supplier
from apps.vouchers import services
from apps.vouchers.services import CodingInput, LineInput, VoucherError

from .test_access import as_user, person
from .test_payments import bank, fresh, pay  # noqa: F401  (bank is a fixture)
from .test_vouchers import attach, payee, vt

# ruff: noqa: F811  (bank is a fixture shared with test_payments)

pytestmark = pytest.mark.django_db

MAY = date(2026, 5, 12)


@pytest.fixture(autouse=True)
def memory_storage(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


@pytest.fixture
def clerk():
    return person("clerk@sml.lk", "clerk", all_divisions=True)


@pytest.fixture
def accountant():
    return person("accountant@sml.lk", "accountant", all_divisions=True)


@pytest.fixture
def director():
    return person("director@sml.lk", "director", all_divisions=True)


@pytest.fixture
def cashier():
    return person("cashier@sml.lk", "cashier", all_divisions=True)


@pytest.fixture
def period(director):
    return catchup.open_(director, date(2026, 4, 1), date(2027, 3, 31))


def ws():
    return Division.objects.get(code="WS")


def past(clerk, day=MAY, invoice_date=date(2026, 5, 3), code="S0001"):
    return services.save(
        clerk,
        None,
        voucher_type=vt("CHQ"),
        division=ws(),
        payee=Supplier.objects.filter(code=code).first() or payee(code=code),
        description="Steel, May 2026",
        lines=[LineInput(amount="1000.00", invoice_no=f"LS-{day:%m%d}", invoice_date=invoice_date)],
        past_date=day,
    )


def through(clerk, accountant, director, voucher):
    attach(clerk, voucher)
    services.submit(clerk, voucher)
    services.code_lines(
        accountant,
        voucher,
        [CodingInput(line_no=1, account=Account.objects.get(number="6210"), division=ws())],
    )
    services.approve(accountant, voucher, "coded")
    return services.approve(director, fresh(voucher))


def test_a_past_voucher_is_dated_and_numbered_on_its_own_day(clerk, period):
    voucher = past(clerk)
    assert voucher.catch_up and voucher.voucher_date == MAY
    assert voucher.number == "WS260512001"
    # A bill months old needs no "Yes, the date is right" tick inside the catch-up period.
    assert voucher.lines.get().old_date_confirmed is False


def test_its_date_must_be_inside_the_open_catch_up_period(clerk, director):
    with pytest.raises(VoucherError, match="not been opened"):
        past(clerk)
    catchup.open_(director, date(2026, 4, 1), date(2026, 6, 30))
    with pytest.raises(VoucherError, match="outside the catch-up period"):
        past(clerk, day=date(2026, 7, 1), code="S0002")


def test_its_date_never_changes(clerk, period):
    voucher = past(clerk)
    with pytest.raises(VoucherError, match="cannot change"):
        services.save(
            clerk,
            voucher,
            voucher_type=vt("CHQ"),
            payee=voucher.payee,
            lines=[LineInput(amount="1000.00", invoice_no="LS-5501")],
            past_date=date(2026, 5, 13),
        )


def test_it_still_needs_all_three_approvals_and_is_owed_on_its_own_day(
    clerk, accountant, director, cashier, bank, period
):
    voucher = past(clerk)
    attach(clerk, voucher)
    services.submit(clerk, voucher)
    services.code_lines(
        accountant,
        voucher,
        [CodingInput(line_no=1, account=Account.objects.get(number="6210"), division=ws())],
    )
    services.approve(accountant, voucher, "coded")
    assert fresh(voucher).status == "accountant_approved"
    assert fresh(voucher).accrual_entry is None
    voucher = services.approve(director, fresh(voucher))
    assert voucher.status == "director_approved"
    assert fresh(voucher).accrual_entry.entry_date == MAY
    payment = pay(cashier, voucher, bank, "1000.00", payment_date=date(2026, 5, 20))
    assert payment.journal_entry.entry_date == date(2026, 5, 20)
    assert fresh(voucher).status == "paid"


def test_the_clerk_cannot_approve_their_own_past_voucher(clerk, accountant, period):
    voucher = past(clerk)
    attach(clerk, voucher)
    services.submit(clerk, voucher)
    with pytest.raises(VoucherError):
        services.approve(clerk, fresh(voucher), "mine")


def test_a_normal_voucher_still_asks_about_an_old_invoice(clerk, period):
    with pytest.raises(VoucherError, match="more than 2 months old"):
        services.save(
            clerk,
            None,
            voucher_type=vt("CHQ"),
            division=ws(),
            payee=payee(),
            lines=[LineInput(amount="1000.00", invoice_no="LS-1", invoice_date=date(2026, 5, 3))],
        )


def test_the_clerk_enters_a_past_voucher_through_the_api(clerk, period):
    supplier = payee()
    response = as_user(clerk).post(
        "/api/v1/vouchers/",
        {
            "voucher_type": "CHQ",
            "division": "WS",
            "payee": supplier.pk,
            "past_date": "2026-05-12",
            "lines": [{"amount": "1000.00", "invoice_no": "LS-5501", "invoice_date": "2026-05-03"}],
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["catch_up"] is True and body["voucher_date"] == "2026-05-12"
    assert Decimal(body["total_amount"]) == Decimal("1000")


# --- The month list (P2-30): the Clerk sends a month at once; the Accountant sees what to code


def test_the_clerk_sends_a_month_of_drafts_at_once(clerk, accountant, period):
    first, second = past(clerk), past(clerk, day=date(2026, 5, 20))
    attach(clerk, first)
    attach(clerk, second)
    response = as_user(clerk).post(
        "/api/v1/vouchers/send/", {"ids": [first.pk, second.pk]}, format="json"
    )
    assert response.status_code == 200, response.content
    assert {fresh(first).status, fresh(second).status} == {"submitted"}
    rows = as_user(accountant).get("/api/v1/vouchers/waiting/").json()
    assert [r["to_code"] for r in rows] == [[1], [1]]


def test_nothing_is_sent_when_one_is_refused(clerk, period):
    ready, no_scan = past(clerk), past(clerk, day=date(2026, 5, 20))
    attach(clerk, ready)
    response = as_user(clerk).post(
        "/api/v1/vouchers/send/", {"ids": [ready.pk, no_scan.pk]}, format="json"
    )
    assert response.status_code == 400
    assert list(response.json()["errors"]) == [str(no_scan.pk)]
    assert fresh(ready).status == "draft" and fresh(no_scan).status == "draft"


def test_only_its_creator_sends_a_draft(clerk, period):
    voucher = past(clerk)
    attach(clerk, voucher)
    other = person("clerk2@sml.lk", "clerk", all_divisions=True)
    response = as_user(other).post("/api/v1/vouchers/send/", {"ids": [voucher.pk]}, format="json")
    assert response.status_code == 400
    assert fresh(voucher).status == "draft"


def test_the_accountant_approves_a_coded_month_together(clerk, accountant, director, period):
    first, second = past(clerk), past(clerk, day=date(2026, 5, 20))
    for voucher in (first, second):
        attach(clerk, voucher)
    services.submit_many(clerk, [first.pk, second.pk])
    services.code_lines(
        accountant,
        fresh(first),
        [CodingInput(line_no=1, account=Account.objects.get(number="6210"), division=ws())],
    )
    # One still uncoded: nothing is approved.
    with pytest.raises(services.BulkRefused):
        services.decide_many(
            accountant,
            [services.Decision(first.pk, "approve"), services.Decision(second.pk, "approve")],
        )
    assert fresh(first).status == "submitted"
    services.code_lines(
        accountant,
        fresh(second),
        [CodingInput(line_no=1, account=Account.objects.get(number="6210"), division=ws())],
    )
    services.decide_many(
        accountant,
        [services.Decision(first.pk, "approve"), services.Decision(second.pk, "approve")],
    )
    assert {fresh(first).status, fresh(second).status} == {"accountant_approved"}
    rows = as_user(director).get("/api/v1/vouchers/waiting/").json()
    assert [r["to_code"] for r in rows] == [[], []]
