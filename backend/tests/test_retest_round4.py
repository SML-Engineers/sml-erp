"""Retest round 4 (15 Dec 2026): purchasing and stores fixes the owner asked for."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.core import access_admin
from apps.core.access import AccessError, effective_access
from apps.core.models import Role
from apps.inventory import items
from apps.masters.models import Currency, Supplier
from apps.purchasing import orders
from apps.purchasing import requests as pr
from apps.purchasing.orders import LineInput, PurchasingError

from .test_access import as_user, person
from .test_purchase_orders import im

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def buyer():
    return person("buyer@sml.lk", "purchasing_officer", all_divisions=True)


@pytest.fixture
def planner():
    return person("planner@sml.lk", "production_planner", all_divisions=True)


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


@pytest.fixture
def resin(buyer):
    return items.create_item(
        buyer,
        {"code": "PP-H", "name": "PP homopolymer", "category": "raw_material", "unit": "kg"},
    )


@pytest.fixture
def cap(buyer):
    return items.create_item(
        buyer, {"code": "CAP-28", "name": "Cap 28 mm", "category": "finished", "unit": "pcs"}
    )


def supplier(code="S0001", vat_no=""):
    return Supplier.objects.create(
        code=code,
        name=f"Supplier {code}",
        vat_no=vat_no,
        currency=Currency.objects.get(code="LKR"),
    )


# --- Purchase requests ---------------------------------------------------------------------


def test_a_request_asks_for_each_bought_item_once(planner, resin, cap):
    lines = [pr.LineInput(item=resin, quantity="10"), pr.LineInput(item=resin, quantity="5")]
    with pytest.raises(PurchasingError, match="PP-H is already on the request"):
        pr.create(planner, division=im(), lines=lines)
    with pytest.raises(PurchasingError, match="CAP-28 is a part we make"):
        pr.create(planner, division=im(), lines=[pr.LineInput(item=cap, quantity="10")])


def test_the_planner_leaves_the_supplier_to_purchasing(planner, buyer, resin):
    vendor = supplier()
    with pytest.raises(PurchasingError, match="Purchasing chooses the supplier"):
        pr.create(planner, division=im(), supplier=vendor, lines=[pr.LineInput(resin, "10")])
    made = pr.create(planner, division=im(), lines=[pr.LineInput(resin, "10")])
    pr.save(planner, made, lines=[pr.LineInput(resin, "12")])
    seen = as_user(planner).get(f"/api/v1/purchase-requests/{made.pk}/").json()
    assert seen["can_choose_supplier"] is False and seen["supplier"] is None
    # Purchasing sees and chooses it.
    pr.PurchaseRequest.objects.filter(pk=made.pk).update(supplier=vendor)
    seen = as_user(buyer).get(f"/api/v1/purchase-requests/{made.pk}/").json()
    assert seen["supplier"]["code"] == "S0001"
    listed = as_user(planner).get("/api/v1/purchase-requests/").json()
    assert [r["supplier"] for r in listed] == [None]


# --- Purchase orders -------------------------------------------------------------------------


def test_a_po_line_takes_vat_unless_another_code_is_chosen(buyer, resin):
    from apps.accounting import taxes
    from apps.accounting.models import TaxCode, TaxComponent

    accountant = person("accountant@sml.lk", "accountant", all_divisions=True)
    taxes.add_rate(
        accountant,
        TaxComponent.objects.get(code="VAT"),
        effective_from=timezone.localdate() - timedelta(days=400),
        rate="18",
    )
    registered = supplier("S0001", vat_no="114-567890-7000")
    po = orders.create(
        buyer,
        supplier=registered,
        division=im(),
        lines=[LineInput(resin, "10", "420")],
        default_tax=True,
    )
    line = po.lines.get()
    assert (line.tax_code.code, line.tax_amount) == ("VAT", D("756.00"))
    assert po.leave_vat_off is False
    # A supplier who is not VAT registered cannot charge VAT.
    small = supplier("S0002")
    po = orders.create(
        buyer,
        supplier=small,
        division=im(),
        lines=[LineInput(resin, "10", "420")],
        default_tax=True,
    )
    assert po.lines.get().tax_code.code == "NO-TAX"
    # A line purchasing chose stays as chosen.
    po = orders.create(
        buyer,
        supplier=registered,
        division=im(),
        lines=[LineInput(resin, "10", "420", TaxCode.objects.get(code="NO-TAX"))],
        default_tax=True,
    )
    assert po.lines.get().tax_code.code == "NO-TAX"


# --- Roles -----------------------------------------------------------------------------------


def test_the_admin_sets_a_special_action_for_a_whole_role(admin, planner, buyer, resin):
    another = person("planner2@sml.lk", "production_planner", all_divisions=True)
    role = Role.objects.get(code="production_planner")
    with pytest.raises(AccessError, match="reason"):
        access_admin.set_role_action(admin, role, "raise_purchase_requests", False, "")
    with pytest.raises(AccessError, match="Only the Admin"):
        access_admin.set_role_action(buyer, role, "raise_purchase_requests", False, "x")
    with pytest.raises(AccessError, match="person by person"):
        access_admin.set_role_action(admin, role, "issue_tax_invoices", True, "x")
    client = as_user(admin)
    shown = client.get("/api/v1/roles/actions/").json()
    assert "raise_purchase_requests" in [a["action"] for a in shown["actions"]]
    assert "issue_tax_invoices" in [a["action"] for a in shown["per_person_only"]]
    taken = client.put(
        "/api/v1/roles/actions/",
        {
            "role": "production_planner",
            "action": "raise_purchase_requests",
            "on": False,
            "reason": "Only stores and purchasing raise requests",
        },
        format="json",
    )
    assert taken.status_code == 200, taken.json()
    assert not pr.can_raise(planner) and not pr.can_raise(another)
    # One person can still be given it on their own page.
    access_admin.create_override(
        admin,
        another,
        effect="grant",
        reason="Covers for stores",
        action="raise_purchase_requests",
    )
    another.__dict__.pop("_effective_access", None)
    assert effective_access(another).can("raise_purchase_requests")
    # Given back to the role.
    access_admin.set_role_action(admin, role, "raise_purchase_requests", True, "Planners again")
    planner.__dict__.pop("_effective_access", None)
    assert pr.can_raise(planner)
    assert as_user(planner).get("/api/v1/roles/actions/").status_code == 403
