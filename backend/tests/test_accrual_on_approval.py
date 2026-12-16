"""Owner's answer A (Round 5 retest, 16 Dec 2026): a bill counts as owed once the Director
approves it. The costs are booked then (Dr cost, Cr Accounts payable); payments pay off the
payable; cancelling or amending reverses the booking; it is never changed."""

from decimal import Decimal

import pytest
from django.db import transaction
from django.db.models import Sum
from django.db.utils import DatabaseError

from apps.accounting.models import Account, JournalEntry, JournalLine
from apps.accounting.sources import paths
from apps.payments import accruals
from apps.purchasing import payables
from apps.vouchers import services as vouchers
from apps.vouchers.models import Voucher
from apps.vouchers.services import CodingInput, LineInput

from . import test_payments
from .test_access import person
from .test_invoice_vouchers import pays, posted_invoice, supplier_named, voucher_for
from .test_payments import TODAY, entry_lines, fresh, pay
from .test_voucher_amendments import approved, div, through_approval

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
def director():
    return person("director@sml.lk", "director", all_divisions=True)


@pytest.fixture
def cashier():
    return person("cashier@sml.lk", "cashier", all_divisions=True)


def ledger(supplier) -> Decimal:
    """What the Accounts payable ledger says we owe the supplier."""
    sums = JournalLine.objects.filter(
        account__system_role="accounts_payable", supplier=supplier
    ).aggregate(c=Sum("credit"), d=Sum("debit"))
    return (sums["c"] or Decimal("0")) - (sums["d"] or Decimal("0"))


def cost_booked(account="6210") -> Decimal:
    sums = JournalLine.objects.filter(account__number=account).aggregate(
        d=Sum("debit"), c=Sum("credit")
    )
    return (sums["d"] or Decimal("0")) - (sums["c"] or Decimal("0"))


def test_the_bill_is_owed_once_the_director_approves(clerk, accountant, director, cashier, bank):
    voucher = approved(clerk, accountant, director)
    entry = fresh(voucher).accrual_entry
    assert entry is not None and entry.source_type == "voucher_accrual"
    assert entry.source_id == voucher.number and entry.entry_date == TODAY
    assert entry.posted_by == director
    assert paths([("voucher_accrual", voucher.number)]) == {
        ("voucher_accrual", voucher.number): f"/vouchers/{voucher.pk}"
    }
    # Owed in the ledger and in the payables report alike; the cost is in this month's P&L.
    assert ledger(voucher.payee) == Decimal("1000.00")
    assert payables.owed(voucher.payee, TODAY) == Decimal("1000.00")
    assert cost_booked() == Decimal("1000.00")

    pay(cashier, voucher, bank, "400.00")
    assert ledger(voucher.payee) == payables.owed(voucher.payee, TODAY) == Decimal("600.00")
    pay(cashier, voucher, bank, "600.00")
    assert ledger(voucher.payee) == payables.owed(voucher.payee, TODAY) == Decimal("0.00")
    assert cost_booked() == Decimal("1000.00")  # booked once, not again when paid


def test_nothing_is_owed_before_the_director_approves(clerk, accountant, director):
    from .test_vouchers import attach, draft, payee

    voucher = draft(clerk, payee(code="S0009"), LineInput(amount="500.00", invoice_no="X-9"))
    attach(clerk, voucher, content=b"%PDF-1.7 x9")
    vouchers.submit(clerk, voucher)
    vouchers.code_lines(
        accountant,
        voucher,
        [CodingInput(line_no=1, account=Account.objects.get(number="6210"), division=div("WS"))],
    )
    vouchers.approve(accountant, voucher, "coded")
    assert fresh(voucher).status == "accountant_approved"
    assert fresh(voucher).accrual_entry is None and ledger(voucher.payee) == 0


def test_a_cancelled_voucher_is_no_longer_owed(clerk, accountant, director):
    voucher = approved(clerk, accountant, director)
    request = vouchers.request_cancellation(accountant, voucher, "Supplier will not deliver")
    vouchers.decide_cancellation(director, request, True, "agreed")
    entry = fresh(voucher).accrual_entry
    reversal = JournalEntry.objects.get(reversal_of=entry)
    assert "cancelled" in reversal.narration
    assert ledger(voucher.payee) == 0 and cost_booked() == 0
    assert payables.owed(voucher.payee, TODAY) == 0
    assert accruals.live(fresh(voucher)) is None


def test_an_approved_amendment_replaces_the_booking(clerk, accountant, director):
    original = approved(clerk, accountant, director)
    amendment = vouchers.amend(clerk, original, "Supplier sent a corrected invoice")
    vouchers.save(
        clerk,
        amendment,
        voucher_type=amendment.voucher_type,
        payee=amendment.payee,
        description=amendment.description,
        lines=[LineInput(amount="1150.00", invoice_no="INV-7A")],
    )
    vouchers.submit(clerk, fresh(amendment))
    vouchers.code_lines(
        accountant,
        fresh(amendment),
        [CodingInput(line_no=1, account=Account.objects.get(number="6210"), division=div("WS"))],
    )
    # While the amendment waits, the original's booking stands.
    assert ledger(original.payee) == Decimal("1000.00")
    done = through_approval(accountant, director, fresh(amendment))
    assert accruals.live(fresh(original)) is None  # reversed
    assert accruals.live(fresh(done)) is not None
    assert ledger(original.payee) == Decimal("1150.00")
    assert payables.owed(original.payee, TODAY) == Decimal("1150.00")
    assert cost_booked() == Decimal("1150.00")


def test_a_rejected_amendment_keeps_the_original_booking(clerk, accountant, director):
    original = approved(clerk, accountant, director)
    amendment = vouchers.amend(clerk, original, "Change the amount")
    vouchers.submit(clerk, amendment)
    vouchers.reject(accountant, fresh(amendment), "The original amount was right")
    assert fresh(original).status == "director_approved"
    assert accruals.live(fresh(original)) is not None
    assert ledger(original.payee) == Decimal("1000.00")


def test_a_voucher_approved_before_the_change_is_paid_as_before(
    clerk, accountant, director, cashier, bank, monkeypatch
):
    monkeypatch.setattr(accruals, "accrue", lambda user, voucher: None)
    voucher = approved(clerk, accountant, director)
    monkeypatch.undo()
    assert fresh(voucher).accrual_entry is None
    payment = pay(cashier, voucher, bank, "1000.00")
    assert entry_lines(payment) == [
        ("1030", None, Decimal("0.00"), Decimal("1000.00")),
        ("6210", "IM", Decimal("400.00"), Decimal("0.00")),
        ("6210", "WS", Decimal("600.00"), Decimal("0.00")),
    ]
    assert ledger(voucher.payee) == 0


def test_the_booking_is_never_changed(clerk, accountant, director):
    voucher = approved(clerk, accountant, director)
    with pytest.raises(DatabaseError, match="already has its accrual"), transaction.atomic():
        Voucher.objects.filter(pk=voucher.pk).update(accrual_entry=None)
    assert accruals.accrue(director, fresh(voucher)) is None  # never twice


def test_a_voucher_paying_a_supplier_invoice_is_not_booked_again(accountant, director):
    clerk = person("clerk-im@sml.lk", "clerk", divisions=("IM",))
    supplier = supplier_named("S0001", "Fasteners Lanka")
    invoice = posted_invoice(clerk, director, supplier)
    assert ledger(supplier) == Decimal("12500.00")  # owed since the invoice was posted
    voucher = voucher_for(clerk, supplier, pays(invoice, "12500.00"))
    from .test_vouchers import attach

    attach(clerk, voucher, content=b"%PDF-1.7 si")
    vouchers.submit(clerk, voucher)
    through_approval(accountant, director, fresh(voucher))
    assert fresh(voucher).status == "director_approved"
    assert fresh(voucher).accrual_entry is None
    assert ledger(supplier) == Decimal("12500.00")
