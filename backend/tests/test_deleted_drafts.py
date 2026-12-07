"""Deleted drafts in the GRN and supplier return lists (owner, 5 Dec 2026; the Accountant's
answer A6, testing T34): every number is accounted for."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core.models import AuditEvent, Division
from apps.inventory import inspections, items, receipts
from apps.inventory.models import IncomingInspection
from apps.masters.models import Currency, Supplier
from apps.purchasing import orders, returns
from apps.purchasing.orders import LineInput as POLine
from apps.purchasing.returns import LineInput

from .test_access import as_user, person

pytestmark = pytest.mark.django_db
TODAY = timezone.localdate()


@pytest.fixture
def stores():
    return person("stores@sml.lk", "store_supervisor", divisions=("IM",))


@pytest.fixture
def order():
    buyer = person("buyer@sml.lk", "purchasing_officer", all_divisions=True)
    supplier = Supplier.objects.create(
        code="S0001", name="Inserts Lanka", currency=Currency.objects.get(code="LKR")
    )
    item = items.create_item(
        buyer, {"code": "M8-INSERT", "name": "Insert", "category": "bought_out", "unit": "pcs"}
    )
    made = orders.create(
        buyer,
        supplier=supplier,
        division=Division.objects.get(code="IM"),
        delivery_date=TODAY + timedelta(days=7),
        lines=[POLine(item, "100", "100")],
    )
    orders.submit(buyer, made)
    return orders.approve(person("director@sml.lk", "director", all_divisions=True), made)


def test_a_deleted_draft_grn_is_listed_with_who_deleted_it(stores, order):
    kept = receipts.create(stores, order)
    gone = receipts.create(stores, order)
    assert as_user(stores).delete(f"/api/v1/goods-receipts/{gone.pk}/").status_code == 204
    rows = as_user(stores).get("/api/v1/goods-receipts/deleted/").json()
    assert [(r["number"], r["division"], r["supplier"]) for r in rows] == [
        (gone.number, "IM", "S0001 Inserts Lanka")
    ]
    assert rows[0]["deleted_by"] == stores.full_name
    assert rows[0]["date"] == TODAY.isoformat()
    assert rows[0]["deleted_at"]
    assert kept.number < gone.number
    # It comes from the audit log, which no one can change.
    assert AuditEvent.objects.filter(event="goods_receipt_deleted", action="delete").exists()


def test_other_divisions_deleted_drafts_are_not_shown(stores, order):
    receipts.delete(stores, receipts.create(stores, order))
    ws = person("ws-stores@sml.lk", "store_supervisor", divisions=("WS",))
    assert as_user(ws).get("/api/v1/goods-receipts/deleted/").json() == []


def test_the_auditor_sees_deleted_grns(stores, order):
    receipts.delete(stores, receipts.create(stores, order))
    auditor = person("auditor@sml.lk", "auditor", all_divisions=True)
    response = as_user(auditor).get("/api/v1/goods-receipts/deleted/")
    assert response.status_code == 200 and len(response.json()) == 1


def test_people_without_the_stores_list_see_no_deleted_grns(stores, order):
    receipts.delete(stores, receipts.create(stores, order))
    clerk = person("sales@sml.lk", "sales_executive", all_divisions=True)
    response = as_user(clerk).get("/api/v1/goods-receipts/deleted/")
    assert response.status_code == 403 or response.json() == []


def test_a_deleted_draft_return_is_listed(stores, order):
    line = receipts.confirm(stores, receipts.create(stores, order)).lines.get()
    qc = person("qc@sml.lk", "qc_inspector", divisions=("IM",))
    inspection = inspections.start(qc, line)
    inspections.save(qc, inspection, results=[], accepted_quantity="80")
    inspections.decide(qc, inspection, IncomingInspection.Decision.ACCEPTED, "Some bent")
    draft = returns.create(
        stores,
        line.receipt,
        kind="rejected",
        reason="Bent",
        lines=[LineInput(line.pk, f"{line.receipt.number}-1", "20")],
    )
    assert as_user(stores).delete(f"/api/v1/supplier-returns/{draft.pk}/").status_code == 204
    rows = as_user(stores).get("/api/v1/supplier-returns/deleted/").json()
    assert [(r["number"], r["deleted_by"]) for r in rows] == [(draft.number, stores.full_name)]
    assert as_user(stores).get("/api/v1/goods-receipts/deleted/").json() == []
