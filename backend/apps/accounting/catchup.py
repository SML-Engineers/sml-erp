"""The catch-up period (owner, 26 Dec 2026; docs/backlog/phase-2.md P2-30).

The ERP starts from the audited accounts at 31 March 2026. Every document from 1 April 2026
until go-live on 1 April 2027 was issued in QuickBooks; staff enter them again afterwards,
month by month, so the ERP holds the whole financial year.

- The Director opens the period once, for whole months, and can move its end while it is
  open. The Director closes it at go-live; it then stays closed (database guard).
- While it is open, documents dated inside it are entered on the catch-up pages: past sales
  invoices keep their QuickBooks number and date, with no order, delivery or stock. A normal
  tax invoice cannot be dated inside it, so the two numberings never meet.
- Nothing else is relaxed: every posting still goes through the journal (balanced, no
  posting into a closed month), and the Director closes each month as usual.
"""

import calendar
from datetime import date

from django.db import transaction
from django.utils import timezone

from apps.core.access import effective_access
from apps.core.audit import audit_context
from apps.core.models import User

from .models import CatchUpPeriod
from .services import AccountingError


def _director(user: User) -> None:
    if not effective_access(user).can("close_period"):
        raise AccountingError("Only the Director opens and closes the catch-up period.")


def month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def current() -> CatchUpPeriod | None:
    return CatchUpPeriod.objects.select_related("opened_by", "closed_by").first()


def open_period() -> CatchUpPeriod | None:
    period = current()
    return period if period is not None and period.is_open else None


def covers(day: date | None) -> bool:
    """True when the catch-up period is open and the day is inside it."""
    period = open_period()
    return bool(period and day and period.start <= day <= period.end)


def require(day: date | None, what: str = "The date") -> CatchUpPeriod:
    """The open period, when the day is inside it; otherwise the reason it is refused."""
    period = current()
    if period is None:
        raise AccountingError("The catch-up period has not been opened: the Director opens it.")
    if not period.is_open:
        raise AccountingError(
            f"The catch-up period closed on {timezone.localtime(period.closed_at):%d/%m/%Y}: "
            "past documents can no longer be entered."
        )
    if day is None:
        raise AccountingError(f"{what} is required.")
    if not period.start <= day <= period.end:
        raise AccountingError(
            f"{what} {day:%d/%m/%Y} is outside the catch-up period "
            f"({period.start:%d/%m/%Y} to {period.end:%d/%m/%Y})."
        )
    return period


def _months(start: date, end: date) -> tuple[date, date]:
    if start is None or end is None:
        raise AccountingError("Give the first and the last month of the catch-up period.")
    start, end = start.replace(day=1), month_end(end)
    if end < start:
        raise AccountingError("The last month cannot be before the first.")
    return start, end


def open_(user: User, start: date, end: date) -> CatchUpPeriod:
    """Open the period for whole months, from the month of `start` to the month of `end`."""
    _director(user)
    start, end = _months(start, end)
    if start > timezone.localdate():
        raise AccountingError("The catch-up period must start in the past.")
    with audit_context("catch_up_opened"), transaction.atomic():
        if CatchUpPeriod.objects.select_for_update().exists():
            raise AccountingError("The catch-up period has been opened already.")
        return CatchUpPeriod.objects.create(start=start, end=end, opened_by=user)


def change_end(user: User, end: date, reason: str) -> CatchUpPeriod:
    """Move the last month while the period is open (for example when go-live moves)."""
    _director(user)
    if not (reason or "").strip():
        raise AccountingError("Give a reason for changing the end of the catch-up period.")
    with audit_context("catch_up_end_changed", reason), transaction.atomic():
        period = CatchUpPeriod.objects.select_for_update().first()
        if period is None or not period.is_open:
            raise AccountingError("There is no open catch-up period.")
        _, end = _months(period.start, end)
        later = _documents_after(end)
        if later:
            raise AccountingError(
                f"{later} is dated after {end:%d/%m/%Y}: the period cannot end before it."
            )
        period.end = end
        period.save(update_fields=["end"])
        return period


def _documents_after(end: date) -> str:
    from apps.sales.models import TaxInvoice

    last = (
        TaxInvoice.objects.filter(catch_up=True, invoice_date__gt=end)
        .exclude(number="")
        .order_by("-invoice_date")
        .first()
    )
    return f"Past invoice {last.number}" if last else ""


def close(user: User, reason: str = "") -> CatchUpPeriod:
    """Close the period at go-live: from then on nothing more is entered as catch-up."""
    _director(user)
    with audit_context("catch_up_closed", reason), transaction.atomic():
        period = CatchUpPeriod.objects.select_for_update().first()
        if period is None or not period.is_open:
            raise AccountingError("There is no open catch-up period.")
        from apps.sales.models import TaxInvoice

        drafts = TaxInvoice.objects.filter(catch_up=True, status=TaxInvoice.Status.DRAFT).count()
        if drafts:
            raise AccountingError(
                f"{drafts} past invoice draft(s) are not recorded yet: record or delete them first."
            )
        period.closed_by = user
        period.closed_at = timezone.now()
        period.save(update_fields=["closed_by", "closed_at"])
        return period


def as_dict(period: CatchUpPeriod | None) -> dict | None:
    if period is None:
        return None
    return {
        "start": period.start,
        "end": period.end,
        "is_open": period.is_open,
        "opened_by": period.opened_by.full_name,
        "opened_at": period.opened_at,
        "closed_by": period.closed_by.full_name if period.closed_by else None,
        "closed_at": period.closed_at,
    }
