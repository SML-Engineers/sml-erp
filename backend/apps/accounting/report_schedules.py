"""Saved reports emailed by themselves (report builder part 2, owner 25 Dec 2026).

- The owner of a saved report chooses how often (every day, every week on a weekday, every
  month on a day from 1 to 28) and who gets it, from the system's active users.
- Each person gets the report run with their own access and divisions, never the owner's:
  someone who may not see the report's data source is left out and the owner sees why.
- Moving periods in the filters ("last month") are worked out on the day it is sent, so a
  monthly report on the 1st with "last month" always covers the month just ended.
- The emails go out each morning from the document mailbox with the "report" message of
  Settings → Document email and the Excel file attached, and are kept in the insert-only
  record of emails sent.
"""

from datetime import date

from django.db import transaction
from django.utils import timezone

from apps.core import document_email, exports
from apps.core.audit import audit_context
from apps.core.document_email import EmailError
from apps.core.models import User

from . import report_builder as rb
from .models import ReportSchedule, SavedReport
from .report_builder import ReportError

MAX_RECIPIENTS = 20
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def describe(schedule: ReportSchedule) -> str:
    if schedule.frequency == ReportSchedule.Frequency.WEEKLY:
        return f"Every {WEEKDAYS[schedule.weekday]}"
    if schedule.frequency == ReportSchedule.Frequency.MONTHLY:
        return f"Every month on day {schedule.day_of_month}"
    return "Every day"


def as_dict(schedule: ReportSchedule | None) -> dict | None:
    if schedule is None:
        return None
    people = list(schedule.recipients.order_by("full_name"))
    return {
        "frequency": schedule.frequency,
        "weekday": schedule.weekday,
        "day_of_month": schedule.day_of_month,
        "recipients": [p.pk for p in people],
        "recipient_names": [p.full_name for p in people],
        "is_active": schedule.is_active,
        "description": describe(schedule),
        "last_sent_on": schedule.last_sent_on,
        "last_result": schedule.last_result,
    }


def schedule_of(report: SavedReport) -> ReportSchedule | None:
    return ReportSchedule.objects.filter(report=report).first()


def people() -> list[dict]:
    """Who a report can be sent to: active users with an email address."""
    return [
        {"id": u.pk, "name": u.full_name}
        for u in User.objects.filter(is_active=True).exclude(email="").order_by("full_name")
    ]


def _whole(value, what: str, low: int, high: int) -> int:
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        raise ReportError(f"Choose the {what}.") from None
    if not low <= number <= high:
        raise ReportError(f"Choose the {what}.")
    return number


def set_schedule(
    user: User,
    report: SavedReport,
    *,
    frequency: str,
    weekday=None,
    day_of_month=None,
    recipients=(),
    is_active: bool = True,
) -> ReportSchedule:
    if report.owner_id != user.pk:
        raise ReportError("Only the person who saved a report sets when it is emailed.")
    if frequency not in ReportSchedule.Frequency.values:
        raise ReportError("Choose every day, every week or every month.")
    weekday = (
        _whole(weekday, "day of the week", 0, 6)
        if frequency == ReportSchedule.Frequency.WEEKLY
        else None
    )
    day_of_month = (
        _whole(day_of_month, "day of the month (1 to 28)", 1, 28)
        if frequency == ReportSchedule.Frequency.MONTHLY
        else None
    )
    ids = []
    for value in recipients or []:
        number = _whole(value, "people to send it to", 1, 2**31 - 1)
        if number not in ids:
            ids.append(number)
    if not ids:
        raise ReportError("Choose at least one person to send it to.")
    if len(ids) > MAX_RECIPIENTS:
        raise ReportError(f"A report can be emailed to at most {MAX_RECIPIENTS} people.")
    found = list(User.objects.filter(pk__in=ids, is_active=True).exclude(email=""))
    if len(found) != len(ids):
        raise ReportError("Someone chosen is not an active user with an email address.")
    rb.parse(user, report.definition)  # the owner can still run it
    with transaction.atomic(), audit_context("report_schedule_set"):
        schedule, _ = ReportSchedule.objects.update_or_create(
            report=report,
            defaults={
                "frequency": frequency,
                "weekday": weekday,
                "day_of_month": day_of_month,
                "is_active": bool(is_active),
                "updated_at": timezone.now(),
            },
        )
        schedule.recipients.set(found)
    return schedule


def clear(user: User, report: SavedReport) -> None:
    if report.owner_id != user.pk:
        raise ReportError("Only the person who saved a report stops its emails.")
    with audit_context("report_schedule_cleared"):
        ReportSchedule.objects.filter(report=report).delete()


def is_due(schedule: ReportSchedule, today: date) -> bool:
    if not schedule.is_active or schedule.last_sent_on == today:
        return False
    if schedule.frequency == ReportSchedule.Frequency.WEEKLY:
        return today.weekday() == schedule.weekday
    if schedule.frequency == ReportSchedule.Frequency.MONTHLY:
        return today.day == schedule.day_of_month
    return True


def _period(d: rb.Definition, today: date) -> str:
    """What the report covers, for the email's subject: its moving period, else the day."""
    for _field, op, value in d.filters:
        if op in ("in", "upto"):
            start, end = rb.period_range(value, today)
            if op == "upto":
                return f"up to {end:%d %b %Y}"
            if start == end:
                return f"{start:%d %b %Y}"
            return f"{rb.RELATIVE[value].lower()} ({start:%d %b %Y} to {end:%d %b %Y})"
    return f"{today:%d %b %Y}"


def send_one(schedule: ReportSchedule, today: date) -> tuple[int, list[str]]:
    """Email the report to each person on the list, as their own access shows it."""
    report = schedule.report
    sent, notes = 0, []
    from apps.core.report_rights import may_download, may_see

    for person in schedule.recipients.filter(is_active=True).order_by("full_name"):
        # Owner, 25 Dec 2026: the file goes only to people who may see the report builder's
        # reports and download them.
        if not (may_see(person, "report_builder") and may_download(person, "report_builder")):
            notes.append(f"{person.full_name}: not sent (no right to download reports)")
            continue
        try:
            d = rb.parse(person, report.definition)
            result = rb.run(person, d, today)
        except ReportError as error:
            notes.append(f"{person.full_name}: not sent ({error})")
            continue
        columns, rows = rb.flat(result)
        filters = rb.describe_filters(d, today)
        subtitle = f"{d.source.label} · {result['count']} rows" + (
            f" · {filters}" if filters else ""
        )
        content = exports.xlsx(report.name, subtitle, columns, rows, False)
        period = _period(d, today)
        try:
            message = document_email.draft(
                report.owner,
                "report",
                {
                    "report_name": report.name,
                    "period": period,
                    "recipient_name": person.full_name,
                },
            )
            record = document_email.send(
                report.owner,
                kind="report",
                label=report.name,
                to=[person.email],
                subject=message["subject"][:200],
                body=message["body"],
                attachment=(f"{report.name}.xlsx", content, exports.XLSX),
            )
        except EmailError as error:
            notes.append(f"{person.full_name}: not sent ({error})")
            continue
        if record.status == "sent":
            sent += 1
        else:
            notes.append(f"{person.full_name}: not sent ({record.error})")
    return sent, notes


def send_due(today: date | None = None) -> int:
    """Every morning: the scheduled reports due today, once each. Waits (sends nothing and
    marks nothing) while the document mailbox is not set up."""
    today = today or timezone.localdate()
    if not document_email.account_for("report").is_ready:
        return 0
    total = 0
    schedules = ReportSchedule.objects.filter(is_active=True).select_related(
        "report", "report__owner"
    )
    for schedule in schedules:
        if not is_due(schedule, today) or not schedule.report.owner.is_active:
            continue
        sent, notes = send_one(schedule, today)
        total += sent
        schedule.last_sent_on = today
        schedule.last_result = "\n".join([f"{today}: emailed to {sent}", *notes])[:2000]
        schedule.save(update_fields=["last_sent_on", "last_result"])
    return total
