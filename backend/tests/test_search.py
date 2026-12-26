# ruff: noqa: F811 - fixtures imported from other test modules are used by name
"""One search box for everything (owner, 25 Dec 2026; apps/core/search.py).

A user finds only what their own list pages would show them: the right areas, their divisions,
and for a Sales Executive only their own quotations.
"""

import pytest

from apps.core import search
from apps.core.models import Division
from apps.masters import customers
from apps.vouchers.services import LineInput

from . import test_purchasing_reports as buying
from .test_access import as_user, person
from .test_purchasing_reports import people, supplier  # noqa: F401 (fixtures)
from .test_quotations import draft as quotation
from .test_quotations import line
from .test_vouchers import draft as voucher
from .test_vouchers import payee

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def memory_storage(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


@pytest.fixture
def executive():
    return person("sales@sml.lk", "sales_executive", all_divisions=True)


@pytest.fixture
def manager():
    return person("salesmanager@sml.lk", "sales_manager", all_divisions=True)


@pytest.fixture
def clerk():
    return person("clerk@sml.lk", "clerk", all_divisions=True)


@pytest.fixture
def unilever(executive):
    return customers.create_customer(executive, {"name": "Unilever Sri Lanka"})


def keys(result) -> list[str]:
    return [g["key"] for g in result["groups"]]


def found(result, key) -> list[str]:
    for group in result["groups"]:
        if group["key"] == key:
            return [r["title"] for r in group["results"]]
    return []


def test_a_customer_and_its_quotation_are_found_by_name(executive, unilever):
    q = quotation(executive, unilever)
    result = search.search(executive, "unilever")
    assert keys(result) == ["customers", "quotations"]
    assert found(result, "customers") == ["Unilever Sri Lanka"]
    row = result["groups"][1]["results"][0]
    assert (row["title"], row["url"]) == (q.number, f"/quotations/{q.pk}")
    assert row["subtitle"] == f"Unilever Sri Lanka ({unilever.code})"
    assert row["status"] == "Draft"


def test_found_by_number_and_by_a_drawing_on_a_line(executive, unilever):
    q = quotation(executive, unilever, line(drawing_no="DRG-7781"))
    assert found(search.search(executive, q.number), "quotations") == [q.number]
    assert found(search.search(executive, "drg-7781"), "quotations") == [q.number]


def test_every_word_must_match_in_any_order(executive, unilever):
    q = quotation(executive, unilever, line(description="Gear shaft EN8"))
    assert found(search.search(executive, "shaft unilever"), "quotations") == [q.number]
    assert found(search.search(executive, "shaft bosch"), "quotations") == []


def test_too_short_a_text_finds_nothing(executive, unilever):
    quotation(executive, unilever)
    assert search.search(executive, "u") == {"query": "u", "groups": []}
    assert search.search(executive, "   ")["groups"] == []


def test_a_sales_executive_finds_only_their_own_quotations(executive, manager, unilever):
    other = person("sales2@sml.lk", "sales_executive", all_divisions=True)
    mine = quotation(executive, unilever)
    theirs = quotation(other, unilever)
    assert found(search.search(executive, "unilever"), "quotations") == [mine.number]
    # The Sales Manager approves, so sees everyone's, newest first.
    assert found(search.search(manager, "unilever"), "quotations") == [
        theirs.number,
        mine.number,
    ]


def test_only_the_users_divisions(executive, unilever):
    quotation(executive, unilever)  # a Workshop quotation
    moulding = person("im@sml.lk", "sales_manager", divisions=["IM"])
    assert found(search.search(moulding, "unilever"), "quotations") == []
    assert found(search.search(moulding, "unilever"), "customers") == ["Unilever Sri Lanka"]
    moulding.divisions.add(Division.objects.get(code="WS"))
    moulding = type(moulding).objects.get(pk=moulding.pk)
    assert len(found(search.search(moulding, "unilever"), "quotations")) == 1


def test_each_kind_needs_its_own_area(executive, clerk, unilever):
    supplier = payee("Unilever Packaging Suppliers")
    v = voucher(clerk, supplier, LineInput(amount="1000.00", invoice_no="UL-55"))
    quotation(executive, unilever)
    # The clerk works vouchers: no customers or quotations.
    by_clerk = search.search(clerk, "unilever")
    assert "quotations" not in keys(by_clerk) and "customers" not in keys(by_clerk)
    assert found(by_clerk, "vouchers") == [v.number]
    assert found(search.search(clerk, "UL-55"), "vouchers") == [v.number]
    # The sales executive does not see vouchers or suppliers.
    by_sales = search.search(executive, "unilever")
    assert "vouchers" not in keys(by_sales) and "suppliers" not in keys(by_sales)
    assert {k.key for k in search.kinds_for(executive)}.isdisjoint(
        {"vouchers", "payments", "supplier_invoices", "purchase_orders"}
    )


def test_a_clerk_does_not_find_another_clerks_voucher():
    supplier = payee("Lanka Steel")
    first = person("clerk1@sml.lk", "clerk", all_divisions=True)
    second = person("clerk2@sml.lk", "clerk", all_divisions=True)
    v = voucher(first, supplier)
    assert found(search.search(first, "lanka steel"), "vouchers") == [v.number]
    assert found(search.search(second, "lanka steel"), "vouchers") == []


def test_the_admin_is_kept_from_money():
    admin = person("admin@sml.lk", "system_admin", all_divisions=True)
    kinds = {k.key for k in search.kinds_for(admin)}
    assert "supplier_invoices" not in kinds and "payments" not in kinds


def test_a_few_of_each_kind_then_more_of_one(executive, unilever):
    for _ in range(search.PER_KIND + 2):
        quotation(executive, unilever)
    first = search.search(executive, "unilever")
    group = first["groups"][1]
    assert group["key"] == "quotations"
    assert len(group["results"]) == search.PER_KIND and group["more"] is True
    more = search.search(executive, "unilever", only="quotations")
    assert keys(more) == ["quotations"]
    assert len(more["groups"][0]["results"]) == search.PER_KIND + 2
    assert more["groups"][0]["more"] is False


def test_the_api_needs_a_signed_in_user(client, executive, unilever):
    assert client.get("/api/v1/search/", {"q": "unilever"}).status_code in (401, 403)
    got = as_user(executive).get("/api/v1/search/", {"q": "unilever"})
    assert got.status_code == 200
    assert keys(got.json()) == ["customers"]
    assert got.json()["groups"][0]["results"][0]["url"] == (
        f"/customers?q={unilever.code}&open={unilever.pk}"
    )


def test_a_goods_receipt_is_found_by_its_vehicle_number(people, supplier):
    """Round 10 retest: stores keep the lorry number on the goods received note, and searching
    for it found nothing."""
    from apps.inventory.models import GoodsReceipt

    order = buying.po(people, supplier)
    note = buying.receipts.create(people["stores"], order)
    GoodsReceipt.objects.filter(pk=note.pk).update(vehicle_no="WP LK-7788")
    result = search.search(people["stores"], "lk-7788")
    assert found(result, "goods_receipts") == [note.number]
