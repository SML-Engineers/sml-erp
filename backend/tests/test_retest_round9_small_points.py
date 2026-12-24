"""Retest round 9 (23 Dec 2026), the small points: the paperclip on a voucher that pays a
matched invoice, and the supplier chosen when an approved request is made into an order."""

import pytest

from apps.inventory.models import Item
from apps.masters.models import Supplier
from apps.purchasing import requests as pr

from .test_access import as_user, person
from .test_goods_receipts import buyer, director, im, po  # noqa: F401
from .test_invoice_vouchers import (  # noqa: F401
    accountant,
    clerk,
    invoice,
    memory_storage,
    pays,
    supplier,
    voucher_for,
)

pytestmark = pytest.mark.django_db


# --- The paperclip: the scan is on the invoice, not on the voucher ----------------------------


def _row(user, voucher):
    rows = as_user(user).get("/api/v1/vouchers/").json()
    rows = rows["results"] if isinstance(rows, dict) else rows
    return next(r for r in rows if r["id"] == voucher.pk)


def test_a_voucher_paying_a_scanned_invoice_counts_the_invoice_files(clerk, supplier, invoice):  # noqa: F811
    voucher = voucher_for(clerk, supplier, pays(invoice, "12500.00"))
    row = _row(clerk, voucher)
    assert row["attachments"] == 0  # nothing uploaded on the voucher itself
    assert row["invoice_files"] == 1  # the invoice's scan


def test_a_voucher_with_no_matched_invoice_has_no_invoice_files(clerk, supplier):  # noqa: F811
    from apps.vouchers import services

    voucher = voucher_for(clerk, supplier, services.LineInput(amount="500.00", description="Tea"))
    assert _row(clerk, voucher)["invoice_files"] == 0


# --- Make a purchase order: the supplier last bought from ------------------------------------


def test_the_request_names_the_supplier_last_bought_from(po, director):  # noqa: F811
    planner = person("planner9@sml.lk", "production_planner", all_divisions=True)
    resin = Item.objects.get(code="PP-H-WHITE")
    request = pr.create(planner, division=im(), lines=[pr.LineInput(resin, "100")])
    line = as_user(director).get(f"/api/v1/purchase-requests/{request.pk}/").json()["lines"][0]
    assert line["last_price_supplier_id"] == po.supplier_id


def test_an_inactive_last_supplier_is_not_offered(po, director):  # noqa: F811
    Supplier.objects.filter(pk=po.supplier_id).update(is_active=False)
    planner = person("planner9@sml.lk", "production_planner", all_divisions=True)
    resin = Item.objects.get(code="PP-H-WHITE")
    request = pr.create(planner, division=im(), lines=[pr.LineInput(resin, "100")])
    line = as_user(director).get(f"/api/v1/purchase-requests/{request.pk}/").json()["lines"][0]
    assert line["last_price_supplier"] == po.supplier.name
    assert line["last_price_supplier_id"] is None
