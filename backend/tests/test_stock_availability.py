"""Stock free to promise (owner, 25 Dec 2026, SAP review feature 3): per item and division,
in stock, waiting for QC, on order, requested, being made, promised to production and to
sales, and what is free; one calculation shared with production order shortages; the dated
events behind it and the first date a quantity is free; who may see it."""

from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.utils import timezone

from apps.inventory import availability
from apps.inventory.models import Item, StockMovement, Store
from apps.production import orders
from apps.purchasing import requests as purchase_requests
from apps.sales import orders as sales_orders

from .test_access import as_user, may_download, person
from .test_production_orders import (  # noqa: F401
    cap,
    for_stock,
    manager,
    need,
    planner,
    stock,
    storeman,
)
from .test_sales_orders import (  # noqa: F401
    call_offs,
    director,
    executive,
    from_quote,
    unilever,
    won,
)

pytestmark = pytest.mark.django_db
URL = "/api/v1/stock-availability/"
TODAY = timezone.localdate()


def im():
    return Store.objects.get(code="IM-MAIN").division


def shown(code: str) -> availability.Figures:
    item = Item.objects.get(code=code)
    return availability.figures([item], [im()]).get((item.pk, im().pk), availability.Figures())


def quarantine(code, quantity, user):
    store = Store.objects.get(division=im(), kind=Store.Kind.QUARANTINE)
    StockMovement.objects.create(
        item=Item.objects.get(code=code),
        store=store,
        division=store.division,
        lot_no="Q1",
        kind="received",
        movement_date=TODAY,
        quantity=D(quantity),
        value=D("0"),
        created_by=user,
    )


def test_material_promised_to_released_orders_and_what_is_free(planner, cap, storeman):  # noqa: F811
    stock("PP-H", "60", storeman)
    quarantine("PP-H", "5", storeman)
    first = for_stock(planner)  # needs 47.25 kg PP
    # A draft order promises nothing yet.
    assert shown("PP-H").for_production == D("0")
    orders.release(planner, first)
    pp = shown("PP-H")
    # Goods waiting for QC are shown apart and are never free.
    assert (pp.in_stock, pp.waiting_qc, pp.for_production) == (D("60"), D("5"), D("47.25"))
    assert (pp.free_now, pp.free) == (D("12.75"), D("12.75"))
    # The part being made comes in: 10,000 caps.
    assert shown("CAP-28").being_made == D("10000")

    second = for_stock(planner)
    orders.release(planner, second)
    pp = shown("PP-H")
    assert (pp.for_production, pp.free) == (D("94.5"), D("-34.5"))
    # Production order shortages read the same figures: 34.5 short.
    assert need(second)["PP-H"]["shortage"] == D("34.5")

    request = orders.raise_request(planner, second)
    # A draft request nobody has sent covers nothing (retest round 4).
    assert shown("PP-H").requested == D("0")
    purchase_requests.submit(planner, request)
    pp = shown("PP-H")
    assert (pp.requested, pp.free, pp.free_now) == (D("34.5"), D("0"), D("-34.5"))
    assert need(second)["PP-H"]["shortage"] == D("0")


def test_a_completed_or_cancelled_order_promises_nothing(planner, cap, storeman):  # noqa: F811
    stock("PP-H", "60", storeman)
    order = for_stock(planner)
    orders.release(planner, order)
    orders.cancel(planner, order, "Customer changed the colour")
    assert shown("PP-H").for_production == D("0")
    assert shown("CAP-28").being_made == D("0")


@pytest.fixture
def promised(planner, cap, storeman, executive, from_quote):  # noqa: F811
    """Unilever's order for 10,000 caps: 6,000 in 14 days, 4,000 in 28. 2,000 on the shelf,
    7,000 being made for the order (6,000 by day 14, 1,000 by day 28)."""
    sales_orders.save(
        executive,
        from_quote,
        lines=call_offs(from_quote, (14, "6000"), (28, "4000")),
        customer_po="P1",
    )
    sales_orders.confirm(executive, from_quote)
    line = from_quote.lines.get()
    made = orders.create(
        planner, {"item": "CAP-28", "quantity": "7000", "purpose": "sales", "sales_line": line.pk}
    )
    orders.release(planner, made)
    stock("CAP-28", "2000", storeman)
    return from_quote


def test_stock_promised_to_sales_orders(promised):
    caps = shown("CAP-28")
    assert (caps.in_stock, caps.being_made, caps.for_sales) == (D("2000"), D("7000"), D("10000"))
    assert (caps.free_now, caps.free) == (D("-8000"), D("-1000"))


def test_the_first_date_a_quantity_is_free(promised, planner):  # noqa: F811
    item = Item.objects.get(code="CAP-28")
    _, events = availability.timeline(item, im())
    steps = [(e.day, e.kind, e.quantity) for e in events]
    day14, day28 = TODAY + timedelta(days=14), TODAY + timedelta(days=28)
    # On each day the promise comes before the arrival, so the balance never looks better.
    assert steps == [
        (TODAY, "stock", D("2000")),
        (day14, "sales", D("-6000")),
        (day14, "production", D("6000")),
        (day28, "sales", D("-4000")),
        (day28, "production", D("1000")),
    ]
    assert availability.promise_date(events, D("1")) is False  # 1,000 short in the end
    stock_order = for_stock(planner, quantity="3000", due_date=TODAY + timedelta(days=40))
    orders.release(planner, stock_order)
    _, events = availability.timeline(item, im())
    # Free for good only once the stock order is in, though 2,000 sit on the shelf today:
    # they are needed on day 14.
    assert availability.promise_date(events, D("500")) == TODAY + timedelta(days=40)
    assert availability.promise_date(events, D("2000")) == TODAY + timedelta(days=40)
    assert availability.promise_date(events, D("2001")) is False


def test_the_page_for_sales_stores_and_planners_in_their_divisions(
    promised,
    executive,  # noqa: F811
    planner,  # noqa: F811
):
    body = as_user(executive).get(URL).json()
    caps = next(r for r in body["rows"] if r["item"]["code"] == "CAP-28")
    assert (caps["division"], caps["in_stock"], caps["for_sales"], caps["free"]) == (
        "IM",
        "2000",
        "10000",
        "-1000",
    )
    assert [r["item"]["code"] for r in as_user(planner).get(f"{URL}?q=cap").json()["rows"]] == [
        "CAP-28"
    ]
    short = as_user(planner).get(f"{URL}?short=1").json()["rows"]
    assert "CAP-28" in {r["item"]["code"] for r in short}
    assert as_user(executive).get(f"{URL}?division=WS").json()["rows"] == []

    item = Item.objects.get(code="CAP-28")
    detail = as_user(executive).get(f"{URL}{item.pk}/IM/?quantity=500").json()
    assert detail["figures"]["free"] == "-1000"
    assert [e["balance"] for e in detail["events"]] == ["2000", "-4000", "2000", "-2000", "-1000"]
    assert detail["events"][1]["document"] == promised.number
    assert detail["promise"] == {"quantity": "500", "possible": False, "date": None}
    assert as_user(may_download(executive)).get(URL, {"export": "xlsx"}).status_code == 200

    # A planner of the Workshop only does not see the moulding plant's stock.
    workshop = person("ws-planner@sml.lk", "production_planner", divisions=["WS"])
    assert as_user(workshop).get(URL).json()["rows"] == []
    assert as_user(workshop).get(f"{URL}{item.pk}/IM/").status_code == 404
    # Payroll has no business here (checked on the server).
    payroll = person("pay@sml.lk", "hr_payroll_officer", all_divisions=True)
    assert as_user(payroll).get(URL).status_code == 403
    assert as_user(payroll).get(f"{URL}{item.pk}/IM/").status_code == 403
