# ruff: noqa: F811 - the fixtures imported from other tests are used by name
"""Stock free to promise with sets (PR 394): each part of a set line is promised in pieces,
and counted part by part as the parts are delivered."""

from decimal import Decimal as D

import pytest

from apps.inventory import availability
from apps.inventory.models import Item

from .test_set_orders import deliver, job, order, parts, planner, ring_items  # noqa: F401
from .test_tax_invoices import accountant, director, executive, setup, stores  # noqa: F401

pytestmark = pytest.mark.django_db


def promised(code):
    item = Item.objects.get(code=code)
    return sum(
        (f.for_sales for (i, _), f in availability.figures([item]).items() if i == item.pk),
        D("0"),
    )


def test_a_set_promises_each_of_its_parts(order, planner, accountant, stores):
    ring_items(accountant)
    a, _, c = parts(order)
    job(planner, order, a, "2")
    job(planner, order, c, "4")
    # 2 sets: 2 rings ID 100 and 4 rings ID 104 (two to a set). ID 102 has no job yet, so
    # its part is not known and nothing is counted for it.
    assert (promised("SR-100"), promised("SR-104")) == (D("2"), D("4"))
    deliver(stores, order, "2", None, "1")
    assert (promised("SR-100"), promised("SR-104")) == (D("0"), D("3"))
    _, events = availability.timeline(Item.objects.get(code="SR-104"), order.division)
    assert [e.quantity for e in events if e.kind == "sales"] == [D("-3")]
