"""Retest round 10 (25 Dec 2026), the small points: a warning when report emails cannot go,
an amount on the approvals list for opening balances, and what a purchase request comes to.
The tax invoice with SSCL inside the price is tested in test_sscl_in_price.py."""

from decimal import Decimal

import pytest

from apps.accounting import quickbooks as qb
from apps.inventory.models import Item
from apps.purchasing import requests as pr

from .test_access import as_user, person
from .test_goods_receipts import buyer, director, im, po  # noqa: F401
from .test_quickbooks_migration import files, masters  # noqa: F401
from .test_quotation_pdf import mailbox, memory_storage  # noqa: F401

pytestmark = pytest.mark.django_db


# --- Report emails: the page says when the mailbox is not set up ------------------------------


def test_the_report_builder_says_whether_the_mailbox_is_set_up(mailbox):  # noqa: F811
    accountant = person("acc10@sml.lk", "accountant", all_divisions=True)
    assert as_user(accountant).get("/api/v1/report-builder/").json()["mailbox_ready"] is True


def test_the_report_builder_warns_when_the_mailbox_is_not_set_up():
    accountant = person("acc10@sml.lk", "accountant", all_divisions=True)
    assert as_user(accountant).get("/api/v1/report-builder/").json()["mailbox_ready"] is False
    assert as_user(accountant).get("/api/v1/report-packs/").json()["mailbox_ready"] is False


def test_report_packs_say_when_the_mailbox_is_set_up(mailbox):  # noqa: F811
    accountant = person("acc10@sml.lk", "accountant", all_divisions=True)
    assert as_user(accountant).get("/api/v1/report-packs/").json()["mailbox_ready"] is True


# --- Approvals list: opening balances show their total ----------------------------------------


def test_opening_balances_waiting_show_their_total_on_the_approvals_list(masters):  # noqa: F811
    accountant = person("accountant@sml.lk", "accountant", all_divisions=True)
    boss = person("director@sml.lk", "director", all_divisions=True)
    qb.submit(accountant, qb.make(accountant, **files()))
    items = as_user(boss).get("/api/v1/approvals/waiting/items/").json()["items"]
    (row,) = [i for i in items if i["document_type"] == "opening_balances"]
    # The opening entry's debits (500,000 cash + 150,000 debtors), as the approve box says.
    assert row["amount"] == "650000.00"


# --- Purchase request: what it comes to at the last prices paid -------------------------------


def test_a_request_gives_what_it_comes_to_at_the_last_prices_paid(po, director):  # noqa: F811
    planner = person("planner10@sml.lk", "production_planner", all_divisions=True)
    resin = Item.objects.get(code="PP-H-WHITE")
    request = pr.create(planner, division=im(), lines=[pr.LineInput(resin, "100")])
    body = as_user(director).get(f"/api/v1/purchase-requests/{request.pk}/").json()
    price = Decimal(body["lines"][0]["last_price"])
    assert body["estimate"] == {"currency": "LKR", "amount": f"{price * 100:.2f}"}


def test_a_request_with_an_item_never_bought_gives_no_amount(po, director):  # noqa: F811
    planner = person("planner10@sml.lk", "production_planner", all_divisions=True)
    resin = Item.objects.get(code="PP-H-WHITE")
    other = Item.objects.create(
        code="NEW-R10", name="Never bought", category="raw_material", unit="kg", created_by=planner
    )
    request = pr.create(
        planner, division=im(), lines=[pr.LineInput(resin, "100"), pr.LineInput(other, "5")]
    )
    body = as_user(director).get(f"/api/v1/purchase-requests/{request.pk}/").json()
    assert body["lines"][1]["last_price"] is None
    assert body["estimate"] is None
