"""A bill counts as owed once the Director approves it (owner's answer A, Round 5 retest).

When a voucher gets its final (Director) approval, the costs it was coded to are booked
then, not when it is paid: Dr each cost account by division (recoverable VAT to its tax
account), Cr Accounts payable for the payee, by division. Each payment then pays off the
payable (Dr Accounts payable, Cr bank) instead of booking the costs again.

Left out, because they are on the books already or are not a bill: lines paying a supplier
invoice (booked when the invoice was posted), advances on a purchase order, advance voucher
types, and vouchers with no payee (internal transfers).

The accrual is never changed (rule 3). If the voucher is cancelled, or replaced by an
amendment the Director approves, the accrual is reversed. Vouchers approved before this
change have no accrual and are paid as before (the cost is booked with the payment).
"""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from apps.accounting import journal
from apps.accounting.models import Account, JournalEntry
from apps.accounting.services import AccountingError
from apps.core.models import User
from apps.vouchers.models import Voucher

SOURCE = "voucher_accrual"


def _payable() -> Account:
    account = Account.objects.filter(system_role="accounts_payable", is_active=True).first()
    if account is None:
        raise AccountingError("There is no active Accounts payable account (Chart of accounts).")
    return account


def accrues(voucher: Voucher) -> bool:
    """Whether this kind of voucher is booked as owed on approval at all."""
    vt = voucher.voucher_type
    return bool(voucher.payee_id and vt.needs_payee and not vt.is_advance)


def live(voucher: Voucher) -> JournalEntry | None:
    """The voucher's accrual, unless it has been reversed."""
    entry = voucher.accrual_entry
    if entry is None or JournalEntry.objects.filter(reversal_of=entry).exists():
        return None
    return entry


def paid_pieces(voucher: Voucher):
    """What a payment of this voucher covers: its cost pieces, with those booked as owed on
    approval turned into Accounts payable (same division)."""
    from .services import Piece, cost_pieces

    pieces = cost_pieces(voucher)
    if live(voucher) is None:
        return pieces
    payable = _payable()
    return [
        Piece(payable, p.division or voucher.division, p.amount) if p.accrues else p for p in pieces
    ]


def accrue(user: User, voucher: Voucher) -> JournalEntry | None:
    """Book the approved voucher's costs as owed. Called inside the approving transaction;
    raises AccountingError (and nothing is saved) if the entry cannot be posted."""
    from .services import cost_pieces

    if voucher.accrual_entry_id or not accrues(voucher):
        return None
    pieces = [p for p in cost_pieces(voucher) if p.accrues and p.amount]
    if not pieces:
        return None
    payable = _payable()
    payee = voucher.payee
    lines = [
        journal.Line(
            account=p.account,
            debit=p.amount,
            division=p.division,
            supplier=payee,
            description=voucher.number,
        )
        for p in pieces
    ]
    owed: dict = defaultdict(lambda: Decimal("0"))
    for p in pieces:
        owed[p.division or voucher.division] += p.amount
    lines += [
        journal.Line(
            account=payable,
            credit=amount,
            division=division,
            supplier=payee,
            description=voucher.number,
        )
        for division, amount in owed.items()
    ]
    entry = journal.post(
        user,
        # A past voucher (catch-up, P2-30) is owed from its own day in the catch-up months.
        entry_date=voucher.voucher_date if voucher.catch_up else timezone.localdate(),
        narration=f"Voucher {voucher.number} approved by the Director: owed to {payee.name}",
        lines=lines,
        source_type=SOURCE,
        source_id=voucher.number,
    )
    Voucher.objects.filter(pk=voucher.pk).update(accrual_entry=entry)
    voucher.accrual_entry = entry
    return entry


def undo(user: User, voucher: Voucher, reason: str) -> JournalEntry | None:
    """Reverse the voucher's accrual (cancelled, or replaced by an approved amendment)."""
    entry = live(voucher)
    if entry is None:
        return None
    return journal.reverse(user, entry, reason=reason, on_date=timezone.localdate())
