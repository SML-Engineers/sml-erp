# ruff: noqa: F811 - fixtures of other test modules are imported and used by name
"""Report builder part 2 (owner, 25 Dec 2026): more data sources, moving periods in date
filters, totals only, "is not" filters and saved reports emailed by themselves."""

from datetime import date

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounting import report_builder as rb
from apps.accounting import report_schedules as schedules
from apps.accounting.models import ReportSchedule, SavedReport
from apps.accounting.report_builder import ReportError
from apps.assets import services as assets
from apps.core.models import SentEmail

from .test_access import as_user, person
from .test_fixed_assets import buy, rate
from .test_journal import accountant, cost, director, sale  # noqa: F401
from .test_quotation_pdf import mailbox, memory_storage  # noqa: F401
from .test_report_builder import COSTS, books  # noqa: F401

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
NEW = (
    "quotations",
    "sales_order_lines",
    "delivery_lines",
    "customer_receipts",
    "po_lines",
    "grn_lines",
    "inspections",
    "fixed_assets",
)


def run(user, definition, today=None):
    return rb.run(user, rb.parse(user, definition), today)


@pytest.fixture
def boss():
    """The Director sees every area (the QC area too, for the inspections)."""
    return person("boss@sml.lk", "director", "qc_inspector", all_divisions=True)


@pytest.mark.parametrize("key", NEW)
def test_every_new_source_runs_with_all_its_columns(boss, key):
    source = rb.SOURCES[key]
    assert source in rb.sources_for(boss)
    columns = [f.key for f in source.fields]
    text = next(f.key for f in source.fields if f.kind == "text")
    numbers = [f.key for f in source.fields if f.kind in ("money", "number")]
    assert run(boss, {"source": key, "columns": columns})["count"] == 0
    assert run(boss, {"source": key, "columns": columns, "group_by": text})["count"] == 0
    summary = run(boss, {"source": key, "columns": [text, *numbers], "summary": True})
    assert summary["count"] == 0
    by_month = {"period": "month", "measure": numbers[0], "group_by": text}
    assert run(boss, {"source": key, "columns": [text]} | by_month)["count"] == 0
    by_division = by_month | {"period": "division"}
    assert run(boss, {"source": key, "columns": [text]} | by_division)["count"] == 0


def test_each_new_source_needs_its_own_area():
    def keys(user):
        return {s.key for s in rb.sources_for(user)}

    clerk = person("clerk@sml.lk", "clerk", all_divisions=True)
    assert not keys(clerk) & {"quotations", "po_lines", "grn_lines", "fixed_assets"}
    stores = person("stores@sml.lk", "store_supervisor", all_divisions=True)
    # A delivery note is the sales or the stores person's: either area will do.
    assert {"delivery_lines", "grn_lines"} <= keys(stores)
    assert "quotations" not in keys(stores)
    qc = person("qc@sml.lk", "qc_inspector", all_divisions=True)
    assert "inspections" in keys(qc)
    with pytest.raises(ReportError, match="do not have access"):
        rb.parse(clerk, {"source": "fixed_assets", "columns": ["code"]})


def test_the_asset_register_shows_depreciation_and_book_value(accountant):
    rate(accountant)
    lathe = buy(accountant)
    assets.post(accountant, assets.prepare(accountant, lathe.depreciation_from.replace(day=1)))
    result = run(
        accountant,
        {"source": "fixed_assets", "columns": ["code", "cost", "accumulated", "book_value"]},
    )
    line = result["rows"][0]["cells"]
    assert (line["cost"], line["accumulated"], line["book_value"]) == (
        "1200000.00",
        "12000.00",
        "1188000.00",
    )


def test_moving_periods():
    day = date(2026, 12, 25)  # a Friday; the financial year starts in April
    assert rb.period_range("today", day) == (day, day)
    assert rb.period_range("yesterday", day) == (date(2026, 12, 24),) * 2
    assert rb.period_range("this_week", day) == (date(2026, 12, 21), date(2026, 12, 27))
    assert rb.period_range("last_week", day) == (date(2026, 12, 14), date(2026, 12, 20))
    assert rb.period_range("last_7_days", day) == (date(2026, 12, 19), day)
    assert rb.period_range("this_month", day) == (date(2026, 12, 1), date(2026, 12, 31))
    assert rb.period_range("last_month", day) == (date(2026, 11, 1), date(2026, 11, 30))
    assert rb.period_range("last_month", date(2027, 1, 5)) == (
        date(2026, 12, 1),
        date(2026, 12, 31),
    )
    assert rb.period_range("this_quarter", day) == (date(2026, 10, 1), date(2026, 12, 31))
    assert rb.period_range("last_quarter", day) == (date(2026, 7, 1), date(2026, 9, 30))
    assert rb.period_range("this_quarter", date(2027, 2, 1)) == (
        date(2027, 1, 1),
        date(2027, 3, 31),
    )
    assert rb.period_range("this_year", day) == (date(2026, 4, 1), date(2027, 3, 31))
    assert rb.period_range("last_year", day) == (date(2025, 4, 1), date(2026, 3, 31))
    assert rb.period_range("this_year", date(2027, 3, 31)) == (
        date(2026, 4, 1),
        date(2027, 3, 31),
    )


def test_a_moving_period_filter_is_worked_out_on_the_day(accountant, books):
    this_month = COSTS | {
        "filters": [*COSTS["filters"], {"field": "date", "op": "in", "value": "this_month"}]
    }
    assert run(accountant, this_month)["rows"][-1]["cells"]["debit"] == "700.00"
    next_month = rb.period_range("this_month", TODAY)[1].replace(day=28)
    later = date(next_month.year + (next_month.month == 12), next_month.month % 12 + 1, 10)
    assert run(accountant, this_month, today=later)["count"] == 0
    last_month = this_month | {
        "filters": [*COSTS["filters"], {"field": "date", "op": "in", "value": "last_month"}]
    }
    assert run(accountant, last_month, today=later)["rows"][-1]["cells"]["debit"] == "700.00"
    up_to = COSTS | {"filters": [{"field": "date", "op": "upto", "value": "yesterday"}]}
    assert run(accountant, up_to)["count"] == 0
    with pytest.raises(ReportError, match="choose a period"):
        rb.parse(accountant, COSTS | {"filters": [{"field": "date", "op": "in", "value": "soon"}]})
    d = rb.parse(accountant, this_month)
    start, end = rb.period_range("this_month", TODAY)
    assert f"Date: this month ({start} to {end})" in rb.describe_filters(d)


def test_totals_only_and_is_not(accountant, books):
    result = run(
        accountant,
        {
            "source": "journal_lines",
            "columns": ["division", "debit", "credit"],
            "filters": [{"field": "account_type", "op": "not", "value": "income"}],
            "summary": True,
        },
    )
    lines = {r["cells"]["division"]: r["cells"] for r in result["rows"] if r["kind"] == "line"}
    assert lines["IM"]["debit"] == "300.00" and lines["WS"]["debit"] == "400.00"
    # Receivable 1,000 and costs 700 on the debit side; on the credit side the bank's 700
    # but not the sale's 1,000, which "is not income" leaves out.
    total = result["rows"][-1]["cells"]
    assert (total["debit"], total["credit"]) == ("1700.00", "700.00")
    with pytest.raises(ReportError, match="cannot be used together"):
        rb.parse(accountant, COSTS | {"summary": True, "period": "month", "measure": "debit"})
    with pytest.raises(ReportError, match="at least one amount"):
        rb.parse(accountant, {"source": "journal_lines", "columns": ["account"], "summary": True})


def test_the_new_ready_made_reports_run(boss):
    keys = {s.key for s in rb.sources_for(boss)}
    for preset in rb.PRESETS:
        if preset["definition"]["source"] in keys:
            run(boss, preset["definition"])


# --- Emailed by themselves -------------------------------------------------------------------


@pytest.fixture
def saved(accountant):
    monthly = COSTS | {
        "filters": [*COSTS["filters"], {"field": "date", "op": "in", "value": "this_month"}]
    }
    return SavedReport.objects.create(name="Costs", definition=monthly, owner=accountant)


def test_only_the_owner_sets_the_schedule(accountant, director, saved):
    with pytest.raises(ReportError, match="Only the person who saved"):
        schedules.set_schedule(director, saved, frequency="daily", recipients=[director.pk])
    with pytest.raises(ReportError, match="day of the month"):
        schedules.set_schedule(
            accountant, saved, frequency="monthly", day_of_month=31, recipients=[director.pk]
        )
    with pytest.raises(ReportError, match="at least one person"):
        schedules.set_schedule(accountant, saved, frequency="daily", recipients=[])
    made = schedules.set_schedule(
        accountant, saved, frequency="weekly", weekday=0, recipients=[director.pk]
    )
    assert schedules.describe(made) == "Every Monday"
    assert made.day_of_month is None
    with pytest.raises(IntegrityError), transaction.atomic():
        ReportSchedule.objects.filter(pk=made.pk).update(frequency="monthly")


def test_when_a_schedule_is_due(accountant, director, saved):
    s = schedules.set_schedule(
        accountant, saved, frequency="monthly", day_of_month=1, recipients=[director.pk]
    )
    assert schedules.is_due(s, date(2027, 1, 1)) and not schedules.is_due(s, date(2027, 1, 2))
    s.last_sent_on = date(2027, 1, 1)
    assert not schedules.is_due(s, date(2027, 1, 1))
    s.frequency, s.weekday = "weekly", 4
    assert schedules.is_due(s, date(2026, 12, 25))  # a Friday
    s.is_active = False
    assert not schedules.is_due(s, date(2026, 12, 25))


def test_each_person_gets_the_report_as_their_access_shows_it(
    accountant, director, saved, books, mailbox
):
    clerk = person("clerk@sml.lk", "clerk", all_divisions=True)
    schedules.set_schedule(accountant, saved, frequency="daily", recipients=[director.pk, clerk.pk])
    assert schedules.send_due(TODAY) == 1
    (email,) = mail.outbox
    assert email.to == [director.email]
    assert email.attachments[0][0] == "Costs.xlsx"
    assert "this month" in email.subject
    record = SentEmail.objects.get()
    assert record.document_type == "report" and record.sent_by == accountant
    s = ReportSchedule.objects.get()
    assert s.last_sent_on == TODAY
    assert "Clerk: not sent (no right to download reports)" in s.last_result
    # Once a day only.
    assert schedules.send_due(TODAY) == 0 and len(mail.outbox) == 1


def test_nothing_is_sent_or_marked_while_the_mailbox_is_not_set_up(accountant, director, saved):
    schedules.set_schedule(accountant, saved, frequency="daily", recipients=[director.pk])
    assert schedules.send_due(TODAY) == 0
    assert ReportSchedule.objects.get().last_sent_on is None


def test_schedule_through_the_api(accountant, director, saved):
    api = as_user(accountant)
    url = f"/api/v1/report-builder/saved/{saved.pk}/schedule/"
    got = api.put(
        url,
        {"frequency": "monthly", "day_of_month": 1, "recipients": [director.pk]},
        format="json",
    )
    assert got.status_code == 200, got.data
    assert got.data["description"] == "Every month on day 1"
    listed = api.get("/api/v1/report-builder/").json()
    assert listed["saved"][0]["schedule"]["recipient_names"] == ["Director"]
    assert {"key": "last_month", "label": "Last month"} in listed["relative"]
    assert any(p["name"] == "Director" for p in listed["people"])
    other = as_user(director)
    assert (
        other.put(url, {"frequency": "daily", "recipients": [1]}, format="json").status_code == 404
    )
    assert api.delete(url).status_code == 204
    assert not ReportSchedule.objects.exists()
