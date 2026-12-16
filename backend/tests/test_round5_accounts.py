"""Owner's retest, Round 5 (16 Dec 2026): Accounts. Problems 1 to 6 and answers B to F."""

from decimal import Decimal

import pytest
from django.db import transaction
from django.db.utils import DatabaseError

from apps.core import access_admin
from apps.core.access import effective_access, kept_from_money
from apps.core.models import Role, RoleAction
from apps.purchasing import payables
from apps.sales import receipt as receipt_pdf
from apps.sales.invoice_printing import total_rows
from apps.sales.models import CustomerReceipt
from apps.vouchers import services as vouchers
from apps.vouchers.services import LineInput

from . import test_payments
from .test_access import as_user, person
from .test_payments import (
    TODAY,
    fresh,
    pay,
    raw_insert,
)
from .test_voucher_amendments import approved
from .test_vouchers import attach, draft, payee

pytestmark = pytest.mark.django_db
bank = test_payments.bank  # a current account with a cheque book (fixture)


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
def accountant2():
    return person("shirani@sml.lk", "accountant", all_divisions=True)


@pytest.fixture
def director():
    return person("director@sml.lk", "director", all_divisions=True)


@pytest.fixture
def cashier():
    return person("cashier@sml.lk", "cashier", all_divisions=True)


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


def give(admin, director, user, **what):
    """The Admin grants, the Director confirms (if sensitive)."""
    override = access_admin.create_override(
        admin, user, effect="grant", reason="Leave cover", **what
    )
    if override.status == "pending":
        access_admin.confirm_override(director, override)
    user.__dict__.pop("_effective_access", None)
    return override


# --- Problem 1 and answer C: who made or approved a voucher never pays it ------------------


def test_an_accountant_who_approved_a_voucher_cannot_pay_it(
    clerk, accountant, director, admin, bank
):
    v = approved(clerk, accountant, director)
    give(admin, director, accountant, action="record_payment")
    assert effective_access(accountant).can("record_payment")
    with pytest.raises(Exception, match="You approved voucher .* someone else must pay it"):
        pay(accountant, v, bank, "100.00")
    assert "pay" not in vouchers.actions(accountant, fresh(v))
    rows = as_user(accountant).get("/api/v1/payments/to-pay/").json()
    assert "someone else" in next(r for r in rows if r["id"] == v.pk)["not_yours"]


def test_someone_covering_for_the_cashier_may_pay_vouchers_they_did_not_touch(
    clerk, accountant, accountant2, director, admin, bank
):
    v = approved(clerk, accountant, director)
    give(admin, director, accountant2, action="record_payment")
    payment = pay(accountant2, v, bank, "100.00")
    assert payment.amount == Decimal("100.00")


def test_the_clerk_who_made_a_voucher_cannot_pay_it(clerk, accountant, director, admin, bank):
    v = approved(clerk, accountant, director)
    give(admin, director, clerk, action="record_payment")
    with pytest.raises(Exception, match="You made voucher"):
        pay(clerk, v, bank, "100.00")


def test_the_database_refuses_a_payment_by_the_approver(clerk, accountant, director, bank):
    v = approved(clerk, accountant, director)
    with (
        pytest.raises(DatabaseError, match="made or approved voucher"),
        transaction.atomic(),
    ):
        raw_insert(fresh(v), bank, "100.00", accountant)
    with (
        pytest.raises(DatabaseError, match="made or approved voucher"),
        transaction.atomic(),
    ):
        raw_insert(fresh(v), bank, "100.00", director)


# --- Problem 2: the payment right works on its own, and needs the Director -----------------


def test_record_payments_alone_lets_a_person_pay(
    clerk, accountant, accountant2, director, admin, bank
):
    v = approved(clerk, accountant, director)
    override = access_admin.create_override(
        admin, accountant2, effect="grant", reason="Leave cover", action="record_payment"
    )
    assert override.status == "pending"
    assert not effective_access(accountant2).has("payments", "enter")
    access_admin.confirm_override(director, override)
    accountant2.__dict__.pop("_effective_access", None)
    assert effective_access(accountant2).has("payments", "enter")
    response = as_user(accountant2).post(
        "/api/v1/payments/",
        {
            "voucher": v.pk,
            "account": bank.pk,
            "method": "cheque",
            "amount": "100.00",
            "payment_date": str(TODAY),
        },
        format="json",
    )
    assert response.status_code == 201, response.content


def test_giving_entry_to_payments_waits_for_the_director(admin, accountant2):
    override = access_admin.create_override(
        admin, accountant2, effect="grant", reason="Leave cover", area="payments", level="enter"
    )
    assert override.is_sensitive and override.status == "pending"
    assert not effective_access(accountant2).has("payments", "enter")


# --- Problem 4: the Admin is kept apart from money -----------------------------------------


def test_the_admin_sees_no_supplier_invoices_or_payables(admin, accountant):
    assert kept_from_money(admin)
    assert not kept_from_money(accountant)
    client = as_user(admin)
    assert client.get("/api/v1/supplier-invoices/").status_code == 403
    assert client.get("/api/v1/payables/aging/").status_code == 403
    assert client.get("/api/v1/auth/me/").json()["user"]["access"]["kept_from_money"] is True
    assert as_user(accountant).get("/api/v1/supplier-invoices/").status_code == 200


# --- Problem 5: plain messages --------------------------------------------------------------


def test_paying_an_unapproved_voucher_says_why(clerk, cashier, bank):
    v = draft(clerk, payee(code="S0009"), LineInput(amount="100.00"))
    response = as_user(cashier).post(
        "/api/v1/payments/",
        {"voucher": v.pk, "account": bank.pk, "method": "cheque", "amount": "100.00"},
        format="json",
    )
    assert response.status_code == 400
    assert "not approved by the Director" in response.json()["detail"]


def test_the_director_sees_names_not_codes_on_access_to_confirm(admin, director, accountant2):
    access_admin.create_override(
        admin, accountant2, effect="grant", reason="Leave cover", action="record_payment"
    )
    grants = as_user(director).get("/api/v1/access-to-confirm/").json()["grants"]
    assert grants[0]["label"] == "Record supplier payments"
    assert grants[0]["created_by_name"] == admin.full_name


# --- Answer B: only bills the Director approved are owed -----------------------------------


def test_payables_count_only_director_approved_bills(clerk, accountant, director):
    owed = approved(clerk, accountant, director)
    waiting = draft(clerk, payee(code="S0011"), LineInput(amount="250.00", invoice_no="D-1"))
    attach(clerk, waiting, content=b"%PDF-1.7 waiting")
    vouchers.submit(clerk, waiting)
    draft(clerk, payee(code="S0012"), LineInput(amount="75.00", invoice_no="D-2"))
    items = payables.open_items(TODAY)
    vouchers_in = {i.get("document") for i in items}
    assert owed.number in vouchers_in
    assert sum(Decimal(str(i["open"])) for i in items) == Decimal("1000.00")


# --- Answer D: bank details person by person -----------------------------------------------


def test_the_accountant_role_no_longer_changes_bank_details(admin, director, accountant2):
    role = Role.objects.get(code="accountant")
    assert not RoleAction.objects.filter(role=role, action="change_bank_details").exists()
    assert not effective_access(accountant2).can("change_bank_details")
    override = access_admin.create_override(
        admin,
        accountant2,
        effect="grant",
        reason="Checks bank letters",
        action="change_bank_details",
    )
    assert override.status == "pending"
    access_admin.confirm_override(director, override)
    accountant2.__dict__.pop("_effective_access", None)
    assert effective_access(accountant2).can("change_bank_details")


# --- Answer E and F: the advance on the invoice; draft receipts ---------------------------


def test_the_printed_invoice_shows_the_advance_and_the_balance(monkeypatch):
    class Advance:
        number = "RC26120001"
        receipt_date = TODAY

    class SetOff:
        advance = Advance()
        amount = Decimal("50000.00")
        set_off_date = TODAY

    class SetOffs:
        def select_related(self, *a):
            return self

        def order_by(self, *a):
            return [SetOff()]

    class NoTaxes:
        def all(self):
            return []

    class Invoice:
        subtotal = Decimal("56846.50")
        discount_total = Decimal("0")
        total_amount = Decimal("56846.50")
        taxes = NoTaxes()
        set_offs = SetOffs()

    rows = total_rows(Invoice())
    labels = [r[0] for r in rows]
    assert labels[-3] == "Total amount including VAT"
    assert labels[-2].startswith("Less: advance received, RC26120001")
    assert rows[-2][1] == "-50,000.00"
    assert rows[-1][:2] == ("Balance to pay", "6,846.50")


def test_a_receipt_printed_before_approval_is_marked_draft():
    mark = receipt_pdf.RECEIPT_MARKS[CustomerReceipt.Status.AWAITING_APPROVAL]
    assert mark.startswith("DRAFT")
