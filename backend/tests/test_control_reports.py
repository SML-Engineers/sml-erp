# ruff: noqa: F811 - fixtures of other test modules are imported and used by name
"""Control reports (owner, 25 Dec 2026): entries posted into closed months, cancelled and
deleted documents, invoice lines with no tax code, and exchange gains and losses."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounting import control_reports, journal
from apps.accounting.journal import Line
from apps.core.models import AuditEvent
from apps.sales import invoices
from apps.sales.services import LineInput as QuoteLine

from .test_access import as_user, person
from .test_journal import acc, cost, div, sale
from .test_tax_invoices import (  # noqa: F401
    accountant,
    deliver,
    director,
    executive,
    make_order,
    setup,
    stores,
)

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
FIRST = TODAY.replace(day=1)
LAST_MONTH = (FIRST - timedelta(days=1)).replace(day=1)
D = Decimal


def test_entries_posted_after_the_month_was_closed(accountant, director):
    on_time = sale(accountant, "1000.00", on=LAST_MONTH)
    journal.set_closed(director, LAST_MONTH, True)
    journal.set_closed(director, LAST_MONTH, False, reason="late supplier invoice")
    late = cost(accountant, "250.00", on=LAST_MONTH)
    journal.set_closed(director, LAST_MONTH, True)
    sale(accountant, "90.00")  # this month was never closed

    found = control_reports.closed_month_exceptions(LAST_MONTH, TODAY)
    assert [r["entry"].pk for r in found] == [late.pk]
    assert found[0]["amount"] == D("250.00")
    assert on_time.pk not in [r["entry"].pk for r in found]

    api = as_user(accountant)
    url = "/api/v1/reports/closed-month-exceptions/"
    params = {"from": LAST_MONTH.isoformat(), "to": TODAY.isoformat()}
    got = api.get(url, params)
    assert got.status_code == 200
    assert [r["entry"]["number"] for r in got.data["rows"]] == [late.number]
    for fmt in ("xlsx", "pdf"):
        assert api.get(url, params | {"export": fmt}).status_code == 200
    clerk = as_user(person("clerk@sml.lk", "clerk", all_divisions=True))
    assert clerk.get(url).status_code == 403


def event(**kw):
    return AuditEvent.objects.create(actor_email="clerk@sml.lk", object_id="1", **kw)


def test_cancelled_and_deleted_documents(accountant, director):
    event(action="delete", object_type="vouchers.voucher", object_repr="Draft voucher 7")
    event(
        action="update",
        object_type="sales.deliverynote",
        object_repr="DN-0004",
        changes={"status": ["issued", "cancelled"]},
        reason="wrong customer",
    )
    event(action="update", object_type="sales.deliverynote", changes={"notes": ["a", "b"]})
    event(action="update", object_type="sales.quotation", changes={"status": ["draft", "sent"]})
    event(action="delete", object_type="core.notification", object_repr="Read notification")

    rows = control_reports.voided_and_deleted(TODAY, TODAY)
    found = {(r["what"], r["document"], r["reason"]) for r in rows}
    assert ("Deleted", "Draft voucher 7", "") in found
    assert ("Cancelled", "DN-0004", "wrong customer") in found
    assert len([r for r in rows if r["document"] in ("Draft voucher 7", "DN-0004")]) == 2
    assert not [r for r in rows if r["kind"] in ("notification", "quotation")]

    url = "/api/v1/reports/voided-deleted/"
    # It reads the audit log, so it needs Audit logs: View.
    clerk = as_user(person("clerk@sml.lk", "clerk", all_divisions=True))
    assert clerk.get(url).status_code == 403
    api = as_user(accountant)
    assert api.get(url).status_code == 200
    assert api.get(url, {"export": "xlsx"}).status_code == 200


def test_invoice_lines_with_no_tax_code(executive, director, stores, accountant):
    order = make_order(
        executive,
        director,
        QuoteLine(description="Jig, mild steel", quantity="2", unit_price="5000.00"),
    )
    deliver(stores, order, "2")
    invoice = invoices.issue(accountant, invoices.create(executive, order))
    rows = control_reports.vat_exceptions(FIRST, TODAY)
    assert [(r["document"], r["problem"], r["amount"]) for r in rows] == [
        (invoice.number, "Line 1 has no tax code", D("10000.00"))
    ]
    api = as_user(accountant)
    got = api.get("/api/v1/reports/vat-exceptions/")
    assert got.status_code == 200 and got.data["rows"][0]["amount"] == "10000.00"
    assert api.get("/api/v1/reports/vat-exceptions/", {"export": "pdf"}).status_code == 200


def test_exchange_gains_realised_and_unrealised(accountant):
    from apps.accounting.models import Account

    gain = Account.objects.get(system_role="exchange_gain")
    loss = Account.objects.get(system_role="exchange_loss")
    unrealised = Account.objects.get(system_role="unrealised_exchange")
    for account, debit, credit in (
        (gain, "0", "1200.00"),
        (loss, "200.00", "0"),
        (unrealised, "0", "500.00"),
    ):
        journal.post(
            accountant,
            entry_date=TODAY,
            narration=f"Exchange {account.name}",
            lines=[
                Line(account=account, debit=D(debit), credit=D(credit), division=div("WS")),
                Line(account=acc("1010"), debit=D(credit), credit=D(debit)),
            ],
        )
    result = control_reports.exchange_gains(FIRST, TODAY)
    assert result["realised"]["total"] == D("1000.00")
    assert result["unrealised"]["total"] == D("500.00")
    api = as_user(accountant)
    got = api.get("/api/v1/reports/exchange-gains/")
    assert got.status_code == 200 and got.data["total"] == "1500.00"
    assert api.get("/api/v1/reports/exchange-gains/", {"export": "xlsx"}).status_code == 200
