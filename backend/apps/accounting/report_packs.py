"""Report packs (QuickBooks' "Process multiple reports" and scheduled report groups; owner,
25 Dec 2026).

- A pack is several of the ERP's fixed reports (trial balance, profit and loss, balance
  sheet, ageing, VAT…) for one moving period, such as last month, emailed together on a
  schedule, each report attached as Excel or PDF, with an optional note in the email.
- Each person on the list gets every report as their own access shows it: the report's own
  page is called as that person, so its permission and division checks apply unchanged. A
  report someone may not see is left out of their email and the owner sees why.
- The period is worked out on the day the pack goes (report_builder.period_range): reports
  over a period get its first and last day, reports at a date get its last day, the VAT
  return gets its month.
"""

from datetime import date

from django.db import transaction
from django.utils import timezone

from apps.core import document_email
from apps.core.audit import audit_context
from apps.core.document_email import EmailError
from apps.core.models import User

from .models import ReportPack
from .report_builder import RELATIVE, ReportError, period_range

MAX_RECIPIENTS = 20
MAX_REPORTS = 15

# key -> (label, API path, how the period is passed: "range", "as_at" or "month", options
# the person may set with the values allowed).
REPORTS = {
    "trial_balance": (
        "Trial balance",
        "/api/v1/reports/trial-balance/",
        "as_at",
        {"compare": ("", "month", "year")},
    ),
    "balance_sheet": (
        "Balance sheet",
        "/api/v1/reports/balance-sheet/",
        "as_at",
        {"compare": ("", "month", "year")},
    ),
    "profit_and_loss": ("Profit and loss", "/api/v1/reports/profit-and-loss/", "range", {}),
    "pnl_columns": (
        "Profit and loss with columns",
        "/api/v1/reports/profit-and-loss/columns/",
        "range",
        {"columns": ("month", "quarter", "division", "compare"), "percent": ("", "1")},
    ),
    "cash_flow": ("Statement of cash flows", "/api/v1/reports/cash-flow/", "range", {}),
    "equity_changes": (
        "Statement of changes in equity",
        "/api/v1/reports/equity-changes/",
        "range",
        {},
    ),
    "ledger_summary": ("General ledger summary", "/api/v1/reports/ledger-summary/", "range", {}),
    "adjusted_trial_balance": (
        "Adjusted trial balance",
        "/api/v1/reports/adjusted-trial-balance/",
        "range",
        {},
    ),
    "closed_month_exceptions": (
        "Entries posted into closed months",
        "/api/v1/reports/closed-month-exceptions/",
        "range",
        {},
    ),
    "vat_exceptions": (
        "Invoice lines with no tax code",
        "/api/v1/reports/vat-exceptions/",
        "range",
        {},
    ),
    "exchange_gains": (
        "Exchange gains and losses",
        "/api/v1/reports/exchange-gains/",
        "range",
        {},
    ),
    "receivables_aging": ("Receivables ageing", "/api/v1/receivables/aging/", "as_at", {}),
    "payables_aging": ("Payables ageing", "/api/v1/payables/aging/", "as_at", {}),
    "vat_return": ("VAT return", "/api/v1/tax-reports/vat/", "month", {}),
    "sscl_return": ("SSCL return", "/api/v1/tax-reports/sscl/", "month", {}),
    "wht_return": ("WHT report", "/api/v1/tax-reports/wht/", "month", {}),
    "stock_on_hand": ("Stock on hand with value", "/api/v1/stock/", "none", {}),
    "open_purchase_orders": (
        "Open purchase orders",
        "/api/v1/purchasing-reports/open-orders/",
        "none",
        {},
    ),
    "grni": ("Goods received not invoiced", "/api/v1/purchasing-reports/grni/", "none", {}),
    "vouchers_pending": (
        "Vouchers pending by approver",
        "/api/v1/vouchers/reports/pending/",
        "none",
        {},
    ),
}
FORMATS = ("xlsx", "pdf")
FREQUENCIES = ReportPack.Frequency


def catalogue() -> list[dict]:
    return [
        {"key": k, "label": v[0], "options": {o: list(vals) for o, vals in v[3].items()}}
        for k, v in REPORTS.items()
    ]


def _whole(value, what: str, low: int, high: int) -> int:
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        raise ReportError(f"Choose the {what}.") from None
    if not low <= number <= high:
        raise ReportError(f"Choose the {what}.")
    return number


def _items(raw) -> list[dict]:
    items = []
    for entry in (raw or [])[:MAX_REPORTS]:
        if not isinstance(entry, dict) or entry.get("report") not in REPORTS:
            raise ReportError("Choose the reports from the list.")
        allowed = REPORTS[entry["report"]][3]
        options = {}
        for name, value in (entry.get("options") or {}).items():
            if name not in allowed or str(value) not in allowed[name]:
                raise ReportError(f"{REPORTS[entry['report']][0]}: {name} cannot be {value!r}.")
            options[name] = str(value)
        items.append({"report": entry["report"], "options": options})
    if not items:
        raise ReportError("Choose at least one report.")
    return items


def save(user: User, pack: ReportPack | None, data: dict) -> ReportPack:
    """Make or change a pack. Only its owner changes it."""
    if pack is not None and pack.owner_id != user.pk:
        raise ReportError("Only the person who made a report pack changes it.")
    name = " ".join(str(data.get("name") or "").split())[:100]
    if not name:
        raise ReportError("Give the pack a name.")
    period = str(data.get("period") or "")
    if period not in RELATIVE:
        raise ReportError("Choose the period the reports cover, such as last month.")
    fmt = str(data.get("format") or "xlsx")
    if fmt not in FORMATS:
        raise ReportError("Send the reports as Excel or PDF.")
    frequency = str(data.get("frequency") or "")
    if frequency not in FREQUENCIES.values:
        raise ReportError("Choose every day, every week or every month.")
    weekday = (
        _whole(data.get("weekday"), "day of the week", 0, 6)
        if frequency == FREQUENCIES.WEEKLY
        else None
    )
    day = (
        _whole(data.get("day_of_month"), "day of the month (1 to 28)", 1, 28)
        if frequency == FREQUENCIES.MONTHLY
        else None
    )
    ids = []
    for value in data.get("recipients") or []:
        number = _whole(value, "people to send it to", 1, 2**31 - 1)
        if number not in ids:
            ids.append(number)
    if not ids:
        raise ReportError("Choose at least one person to send it to.")
    if len(ids) > MAX_RECIPIENTS:
        raise ReportError(f"A pack can be emailed to at most {MAX_RECIPIENTS} people.")
    people = list(User.objects.filter(pk__in=ids, is_active=True).exclude(email=""))
    if len(people) != len(ids):
        raise ReportError("Someone chosen is not an active user with an email address.")
    values = {
        "name": name,
        "items": _items(data.get("items")),
        "period": period,
        "format": fmt,
        "note": str(data.get("note") or "").strip()[:2000],
        "frequency": frequency,
        "weekday": weekday,
        "day_of_month": day,
        "is_active": data.get("is_active", True) is not False,
        "updated_at": timezone.now(),
    }
    with transaction.atomic(), audit_context("report_pack_saved"):
        if pack is None:
            pack = ReportPack.objects.create(owner=user, **values)
        else:
            for k, v in values.items():
                setattr(pack, k, v)
            pack.save()
        pack.recipients.set(people)
    return pack


def delete(user: User, pack: ReportPack) -> None:
    if pack.owner_id != user.pk:
        raise ReportError("Only the person who made a report pack deletes it.")
    with audit_context("report_pack_deleted"):
        pack.delete()


def mine(user: User):
    return ReportPack.objects.filter(owner=user).prefetch_related("recipients").order_by("name")


def describe(pack: ReportPack) -> str:
    from .report_schedules import WEEKDAYS

    if pack.frequency == FREQUENCIES.WEEKLY:
        return f"Every {WEEKDAYS[pack.weekday]}"
    if pack.frequency == FREQUENCIES.MONTHLY:
        return f"Every month on day {pack.day_of_month}"
    return "Every day"


def as_dict(pack: ReportPack) -> dict:
    people = list(pack.recipients.order_by("full_name"))
    return {
        "id": pack.pk,
        "name": pack.name,
        "items": pack.items,
        "item_labels": [REPORTS[i["report"]][0] for i in pack.items if i["report"] in REPORTS],
        "period": pack.period,
        "format": pack.format,
        "note": pack.note,
        "frequency": pack.frequency,
        "weekday": pack.weekday,
        "day_of_month": pack.day_of_month,
        "recipients": [p.pk for p in people],
        "recipient_names": [p.full_name for p in people],
        "is_active": pack.is_active,
        "description": describe(pack),
        "last_sent_on": pack.last_sent_on,
        "last_result": pack.last_result,
    }


def is_due(pack: ReportPack, today: date) -> bool:
    if not pack.is_active or pack.last_sent_on == today:
        return False
    if pack.frequency == FREQUENCIES.WEEKLY:
        return today.weekday() == pack.weekday
    if pack.frequency == FREQUENCIES.MONTHLY:
        return today.day == pack.day_of_month
    return True


def _params(item: dict, period: str, fmt: str, today: date) -> dict:
    start, end = period_range(period, today)
    how = REPORTS[item["report"]][2]
    params = {"export": fmt, **item["options"]}
    if how == "range":
        params |= {"from": start.isoformat(), "to": end.isoformat()}
    elif how == "as_at":
        params["as_at"] = end.isoformat()
    elif how == "month":
        params |= {"year": str(end.year), "month": str(end.month)}
    return params


def run_as(person: User, item: dict, period: str, fmt: str, today: date):
    """The report's own page called as `person`: (file name, bytes, type) or the reason."""
    from django.urls import resolve
    from rest_framework.test import APIRequestFactory, force_authenticate

    label, path = REPORTS[item["report"]][:2]
    request = APIRequestFactory().get(path, _params(item, period, fmt, today))
    force_authenticate(request, user=person)
    match = resolve(path)
    # Its own savepoint: a refusal marks the request's transaction for rollback (DRF with
    # ATOMIC_REQUESTS), which must not spoil the reports that follow.
    with transaction.atomic():
        response = match.func(request, *match.args, **match.kwargs)
    if response.status_code != 200 or not response.get("Content-Disposition"):
        if hasattr(response, "render"):
            response.render()
        detail = getattr(response, "data", None)
        reason = detail.get("detail") if isinstance(detail, dict) else None
        return None, str(reason or ("no access" if response.status_code == 403 else "not made"))
    content = b"".join(response) if response.streaming else response.content
    kind = response["Content-Type"].split(";")[0]
    return (f"{label}.{fmt}", content, kind), ""


def send_one(pack: ReportPack, today: date) -> tuple[int, list[str]]:
    sent, notes = 0, []
    start, end = period_range(pack.period, today)
    words = f"{RELATIVE[pack.period].lower()} ({start:%d %b %Y} to {end:%d %b %Y})"
    for person in pack.recipients.filter(is_active=True).order_by("full_name"):
        files, left_out = [], []
        for item in pack.items:
            if item["report"] not in REPORTS:
                continue
            made, reason = run_as(person, item, pack.period, pack.format, today)
            if made is None:
                left_out.append(f"{REPORTS[item['report']][0]} ({reason})")
            else:
                files.append(made)
        if left_out:
            notes.append(f"{person.full_name}: left out " + "; ".join(left_out))
        if not files:
            continue
        try:
            message = document_email.draft(
                pack.owner,
                "report",
                {"report_name": pack.name, "period": words, "recipient_name": person.full_name},
            )
            body = message["body"]
            if pack.note:
                body = f"{pack.note}\n\n{body}"
            record = document_email.send(
                pack.owner,
                kind="report",
                label=pack.name,
                to=[person.email],
                subject=message["subject"][:200],
                body=body,
                attachment=files[0],
                others=files[1:],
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
    """Every morning: the packs due today, once each; waits while the mailbox is not set up."""
    today = today or timezone.localdate()
    if not document_email.account_for("report").is_ready:
        return 0
    total = 0
    for pack in ReportPack.objects.filter(is_active=True).select_related("owner"):
        if not is_due(pack, today) or not pack.owner.is_active:
            continue
        sent, notes = send_one(pack, today)
        total += sent
        pack.last_sent_on = today
        pack.last_result = "\n".join([f"{today}: emailed to {sent}", *notes])[:2000]
        pack.save(update_fields=["last_sent_on", "last_result"])
    return total
