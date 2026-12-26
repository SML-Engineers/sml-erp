"""Catch-up from the audited accounts at 31 March 2026 (owner, 26 Dec 2026; backlog P2-30):
the catch-up period and past sales invoices typed in with their QuickBooks number and date."""

# ruff: noqa: F811  (fixtures shared with test_tax_invoices)

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.utils import timezone

from apps.accounting import catchup, journal
from apps.accounting.models import CatchUpPeriod, JournalLine, TaxCode
from apps.accounting.services import AccountingError
from apps.core.models import Division
from apps.core.numbering import allocate
from apps.masters import customers
from apps.sales import invoices, past_invoices
from apps.sales.models import TaxInvoice, TaxInvoiceLine
from apps.sales.past_invoices import LineInput, Values
from apps.sales.services import SalesError

from .test_access import as_user, person
from .test_tax_invoices import (  # noqa: F401  (fixtures)
    accountant,
    deliver,
    director,
    executive,
    order,
    setup,
    stores,
)

pytestmark = pytest.mark.django_db

D = Decimal
APR = date(2026, 4, 1)
MAR = date(2027, 3, 31)
TODAY = timezone.localdate()


@pytest.fixture
def period(director):
    return catchup.open_(director, APR, MAR)


@pytest.fixture
def customer(executive):
    return customers.create_customer(
        executive,
        {
            "name": "Lanka Tiles PLC",
            "billing_address": "215 Nawala Road, Nugegoda",
            "tin": "114455667",
            "payment_terms_days": 30,
        },
        confirmed=True,
    )


def ws():
    return Division.objects.get(code="WS")


def shafts(**kw):
    """50 shafts at 2,315.00 = 115,750.00 with SSCL and VAT (the spec's example)."""
    values = {
        "description": "Drive shaft, EN8",
        "quantity": "50",
        "rate": "2315.00",
        "tax_code": TaxCode.objects.get(code="VAT-SSCL"),
    }
    return LineInput(**(values | kw))


def values(customer, number="26APR_W1_01", day=date(2026, 4, 15), total="139487.43", **kw):
    return Values(
        division=ws(),
        customer=customer,
        number=number,
        invoice_date=day,
        printed_total=total,
        lines=kw.pop("lines", [shafts()]),
        **kw,
    )


def recorded(user, customer, **kw):
    confirmed = kw.pop("form_confirmed", False)
    draft = past_invoices.save(user, None, values(customer, **kw))
    return past_invoices.record(user, draft, form_confirmed=confirmed)


# --- The catch-up period ---------------------------------------------------------------------


def test_the_director_opens_the_catch_up_period_for_whole_months(director):
    p = catchup.open_(director, date(2026, 4, 10), date(2027, 3, 5))
    assert (p.start, p.end) == (APR, MAR)
    assert p.is_open and p.opened_by == director
    assert catchup.covers(date(2026, 4, 1)) and catchup.covers(MAR)
    assert not catchup.covers(date(2026, 3, 31)) and not catchup.covers(date(2027, 4, 1))


def test_only_the_director_opens_or_closes_it(accountant, period):
    with pytest.raises(AccountingError, match="Only the Director"):
        catchup.close(accountant)
    with pytest.raises(AccountingError, match="Only the Director"):
        catchup.change_end(accountant, date(2027, 4, 30), "go-live moved")


def test_there_is_only_one_catch_up_period(director, period):
    with pytest.raises(AccountingError, match="opened already"):
        catchup.open_(director, APR, MAR)
    with pytest.raises(DatabaseError), transaction.atomic():
        CatchUpPeriod.objects.create(start=APR, end=MAR, opened_by=director)


def test_it_must_start_in_the_past(director):
    with pytest.raises(AccountingError, match="past"):
        catchup.open_(director, TODAY + timedelta(days=40), TODAY + timedelta(days=400))


def test_the_end_moves_with_a_reason_while_it_is_open(director, period):
    with pytest.raises(AccountingError, match="reason"):
        catchup.change_end(director, date(2027, 4, 30), "")
    assert catchup.change_end(director, date(2027, 4, 2), "go-live moved").end == date(2027, 4, 30)


def test_once_closed_it_stays_closed(director, period):
    catchup.close(director, "go-live")
    assert catchup.open_period() is None
    with pytest.raises(AccountingError, match="no open catch-up"):
        catchup.change_end(director, date(2027, 4, 30), "again")
    with pytest.raises(AccountingError, match="no open catch-up"):
        catchup.close(director)
    with pytest.raises(DatabaseError), transaction.atomic():
        CatchUpPeriod.objects.update(closed_at=None, closed_by=None)
    with pytest.raises(DatabaseError), transaction.atomic():
        CatchUpPeriod.objects.all().delete()


def test_closing_waits_for_the_drafts(director, accountant, period, customer):
    past_invoices.save(accountant, None, values(customer))
    with pytest.raises(AccountingError, match="not recorded yet"):
        catchup.close(director)


# --- Past invoices ---------------------------------------------------------------------------


def test_a_past_invoice_keeps_its_quickbooks_number_and_date_and_is_posted(
    accountant, period, customer
):
    inv = recorded(accountant, customer)
    assert inv.status == TaxInvoice.Status.ISSUED
    assert inv.catch_up and inv.order_id is None
    assert inv.number == "26APR_W1_01"
    assert inv.invoice_date == date(2026, 4, 15)
    assert inv.due_date == date(2026, 5, 15)
    assert (inv.subtotal, inv.tax_total, inv.total_amount) == (
        D("115750.00"),
        D("23737.43"),
        D("139487.43"),
    )
    entry = inv.journal_entry
    assert entry.entry_date == date(2026, 4, 15)
    lines = {
        (x.account.system_role or x.account.number, x.debit, x.credit)
        for x in JournalLine.objects.filter(entry=entry).select_related("account")
    }
    debit = [x for x in lines if x[1]]
    assert debit == [("accounts_receivable", D("139487.43"), D("0"))]
    assert sum(x[2] for x in lines) == D("139487.43")
    assert JournalLine.objects.get(entry=entry, debit__gt=0).customer == customer


def test_a_total_that_differs_from_the_printed_one_is_refused(accountant, period, customer):
    draft = past_invoices.save(accountant, None, values(customer, total="139487.34"))
    with pytest.raises(SalesError, match="add up to 139,487.43.*printed.*139,487.34"):
        past_invoices.record(accountant, draft)
    draft.refresh_from_db()
    assert draft.status == "draft" and draft.journal_entry_id is None


def test_a_number_already_in_the_erp_is_refused(accountant, period, customer):
    recorded(accountant, customer)
    with pytest.raises(SalesError, match="26APR_W1_01 is in the ERP already"):
        past_invoices.save(accountant, None, values(customer))
    past_invoices.save(accountant, None, values(customer, number="26apr_w1_02"))
    with pytest.raises(SalesError, match="26APR_W1_02 is in the ERP already"):
        past_invoices.save(accountant, None, values(customer, number="26APR_W1_02"))


def test_a_number_the_erp_gave_is_refused(accountant, period, customer):
    with transaction.atomic():
        given = allocate("tax_invoice", division=ws(), on_date=date(2026, 4, 2))
    assert given == "26APR_W1_01"
    with pytest.raises(SalesError, match="given by the ERP"):
        past_invoices.save(accountant, None, values(customer))


def test_a_recorded_number_is_never_given_by_the_erp(accountant, director, period, customer):
    recorded(accountant, customer)
    with transaction.atomic():
        assert allocate("tax_invoice", division=ws(), on_date=date(2026, 4, 20)) == "26APR_W1_02"


def test_a_number_of_another_form_must_be_confirmed(accountant, period, customer):
    draft = past_invoices.save(accountant, None, values(customer, number="INV-1001"))
    with pytest.raises(SalesError, match="does not look like.*26APR_W1_01.*Yes, this is"):
        past_invoices.record(accountant, draft)
    with pytest.raises(SalesError, match="May 2026"):
        past_invoices.record(
            accountant,
            past_invoices.save(
                accountant, None, values(customer, number="26APR_W1_09", day=date(2026, 5, 2))
            ),
        )
    assert past_invoices.record(accountant, draft, form_confirmed=True).number == "INV-1001"


def test_dates_outside_the_catch_up_period_are_refused(accountant, period, customer):
    with pytest.raises(SalesError, match="outside the catch-up period"):
        past_invoices.save(accountant, None, values(customer, day=date(2026, 3, 31)))


def test_nothing_is_entered_before_it_opens_or_after_it_closes(accountant, director, customer):
    with pytest.raises(SalesError, match="has not been opened"):
        past_invoices.save(accountant, None, values(customer))
    catchup.open_(director, APR, MAR)
    draft = past_invoices.save(accountant, None, values(customer))
    past_invoices.delete(accountant, draft)
    catchup.close(director)
    with pytest.raises(SalesError, match="closed"):
        past_invoices.save(accountant, None, values(customer))


def test_recording_needs_the_right_to_issue_tax_invoices(executive, accountant, period, customer):
    draft = past_invoices.save(executive, None, values(customer))
    with pytest.raises(SalesError, match="right to issue"):
        past_invoices.record(executive, draft)
    assert past_invoices.record(accountant, draft).status == "issued"


def test_a_closed_month_is_refused(accountant, director, period, customer):
    journal.set_closed(director, date(2026, 4, 1), True)
    draft = past_invoices.save(accountant, None, values(customer))
    with pytest.raises(SalesError, match="closed"):
        past_invoices.record(accountant, draft)


def test_tooling_lines_go_to_the_tooling_account_and_taxes_use_the_dated_rates(
    accountant, period, customer
):
    inv = recorded(
        accountant,
        customer,
        lines=[
            shafts(),
            shafts(description="Mould repair", quantity="1", rate="1000", tooling=True),
        ],
        total=str(D("139487.43") + D("1205.08")),
    )
    accounts = {x.description: x.account.number for x in inv.lines.select_related("account")}
    assert accounts["Drive shaft, EN8"] != accounts["Mould repair"]


def test_a_recorded_past_invoice_never_changes(accountant, period, customer):
    inv = recorded(accountant, customer)
    with pytest.raises(SalesError, match="Only a draft"):
        past_invoices.save(accountant, inv, values(customer, number="26APR_W1_05"))
    with pytest.raises(SalesError, match="Only a draft"):
        past_invoices.delete(accountant, inv)
    with pytest.raises(DatabaseError), transaction.atomic():
        TaxInvoice.objects.filter(pk=inv.pk).update(catch_up=False)


def test_only_catch_up_invoices_have_lines_without_a_delivery(accountant, period, customer):
    inv = past_invoices.save(accountant, None, values(customer))
    line = inv.lines.get()
    normal = TaxInvoice.objects.create(
        customer=customer,
        division=ws(),
        invoice_date=TODAY,
        supply_date=TODAY,
        due_date=TODAY,
        currency=customer.currency,
        created_by=accountant,
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        TaxInvoiceLine.objects.create(
            invoice=normal,
            line_no=1,
            description="x",
            quantity=1,
            rate=1,
            amount=1,
            account=line.account,
        )


def test_past_invoices_are_not_printed_or_emailed(accountant, period, customer):
    inv = recorded(accountant, customer)
    response = as_user(accountant).get(f"/api/v1/tax-invoices/{inv.pk}/pdf/")
    assert response.status_code == 400
    assert "QuickBooks" in response.json()["detail"]
    detail = as_user(accountant).get(f"/api/v1/tax-invoices/{inv.pk}/").json()
    assert detail["catch_up"] is True and detail["can_email"] is False
    assert detail["lines"][0]["delivery_note"] is None


def test_missing_running_numbers_are_listed_per_division_and_month(accountant, period, customer):
    recorded(accountant, customer, number="26APR_W1_01")
    recorded(accountant, customer, number="26APR_W1_04", day=date(2026, 4, 28))
    recorded(accountant, customer, number="26MAY_W1_02", day=date(2026, 5, 3))
    groups = {g["month"]: g for g in past_invoices.numbering(accountant)}
    assert groups["2026-04"]["count"] == 2
    assert groups["2026-04"]["missing"] == ["02", "03"]
    assert groups["2026-05"]["missing"] == ["01"]
    assert groups["2026-04"]["total"] == "278974.86"


def test_a_normal_invoice_cannot_be_dated_in_the_catch_up_period(
    director, executive, stores, accountant, order
):
    catchup.open_(director, TODAY.replace(day=1) - timedelta(days=40), TODAY)
    deliver(stores, order, "50")
    draft = invoices.create(accountant, order)
    with pytest.raises(SalesError, match="catch-up period"):
        invoices.issue(accountant, draft)
    assert not invoices.can_edit(
        accountant, past_invoices.save(accountant, None, values(draft.customer, day=TODAY))
    )


# --- API -------------------------------------------------------------------------------------


def test_the_director_opens_it_on_the_page_and_others_are_refused(director, accountant):
    refused = as_user(accountant).post(
        "/api/v1/catch-up/", {"action": "open", "start": "2026-04-01", "end": "2027-03-31"}
    )
    assert refused.status_code == 400
    ok = as_user(director).post(
        "/api/v1/catch-up/", {"action": "open", "start": "2026-04-01", "end": "2027-03-31"}
    )
    assert ok.status_code == 200, ok.content
    assert ok.json()["period"]["end"] == "2027-03-31"
    assert as_user(accountant).get("/api/v1/catch-up/").json()["period"]["is_open"] is True


def test_typing_and_recording_a_past_invoice_through_the_api(accountant, period, customer):
    client = as_user(accountant)
    body = {
        "division": "WS",
        "customer": customer.pk,
        "number": "26APR_W1_01",
        "invoice_date": "2026-04-15",
        "printed_total": "139,487.43",
        "lines": [
            {
                "description": "Drive shaft, EN8",
                "quantity": "50",
                "rate": "2315",
                "tax_code": "VAT-SSCL",
            }
        ],
    }
    made = client.post("/api/v1/past-invoices/", body, format="json")
    assert made.status_code == 201, made.content
    draft = made.json()
    assert draft["total_amount"] == "139487.43" and draft["can_record"] is True
    assert draft["form_warning"] == ""
    done = client.post(f"/api/v1/past-invoices/{draft['id']}/record/", {}, format="json")
    assert done.status_code == 200, done.content
    assert done.json()["status"] == "issued" and done.json()["journal_entry"]
    listed = client.get("/api/v1/past-invoices/?month=2026-04").json()
    assert [i["number"] for i in listed["invoices"]] == ["26APR_W1_01"]
    assert listed["numbering"][0]["missing"] == []


def test_people_without_sales_or_accounting_cannot_see_them(period):
    hr_only = person("hr@sml.lk", "hr_payroll_officer", all_divisions=True)
    assert as_user(hr_only).get("/api/v1/past-invoices/").status_code == 403


def test_the_catch_up_database_rules_exist():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname FROM pg_trigger WHERE tgname IN "
            "('accounting_catch_up_guard', 'sales_invoice_line_delivery_guard', "
            "'sales_invoice_catch_up_fixed')"
        )
        assert len(cursor.fetchall()) == 3


# --- Past credit notes -----------------------------------------------------------------------


def past_note(user, invoice, number="CN-0007", total="27897.49", day=date(2026, 5, 10)):
    """A price correction of 23,150.00 on the shafts: + SSCL 491.94 + VAT 4,255.55 =
    27,897.49, at the invoice's rates."""
    from apps.sales import credit_notes

    line = invoice.lines.get()
    return credit_notes.create(
        user,
        invoice,
        lines=[credit_notes.LineInput(line, "23150.00")],
        kind="price",
        reason="Price agreed lower",
        credit_date=day,
        catch_up_number=number,
        printed_total=total,
    )


def test_a_past_credit_note_keeps_its_quickbooks_number(accountant, director, period, customer):
    from apps.sales import credit_notes

    inv = recorded(accountant, customer)
    note = past_note(accountant, inv)
    assert note.catch_up and note.catch_up_number == "CN-0007"
    assert note.total_amount == D("27897.49")
    credit_notes.submit(accountant, note)
    note = credit_notes.approve(director, note)
    assert note.status == "approved" and note.number == "CN-0007"
    assert note.journal_entry.entry_date == date(2026, 5, 10)
    response = as_user(accountant).get(f"/api/v1/credit-notes/{note.pk}/pdf/")
    assert response.status_code == 400
    with pytest.raises(SalesError, match="CN-0007 is in the ERP already"):
        past_note(accountant, inv)


def test_a_past_credit_note_needs_its_number_and_the_printed_total(
    accountant, director, period, customer
):
    from apps.sales import credit_notes

    inv = recorded(accountant, customer)
    with pytest.raises(SalesError, match="type the credit note's number"):
        past_note(accountant, inv, number="")
    with pytest.raises(SalesError, match="total printed"):
        past_note(accountant, inv, total="")
    note = past_note(accountant, inv, total="27897.94")
    with pytest.raises(SalesError, match="add up to 27,897.49.*27,897.94"):
        credit_notes.submit(accountant, note)


def test_a_credit_note_after_the_catch_up_period_is_numbered_by_the_erp(
    accountant, director, customer
):
    from apps.sales import credit_notes

    catchup.open_(director, APR, date(2026, 4, 30))
    inv = recorded(accountant, customer)
    note = past_note(accountant, inv, number="", total="", day=date(2026, 5, 10))
    assert not note.catch_up
    credit_notes.submit(accountant, note)
    note = credit_notes.approve(director, note)
    assert note.number.startswith("CN26")
