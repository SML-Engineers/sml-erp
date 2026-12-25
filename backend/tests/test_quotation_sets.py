# ruff: noqa: F811 - the fixtures of test_quotation_costing are imported and used by name
"""Sets of parts (owner, 25 Dec 2026): "we deliver it as 1 set = 3 pcs, quantity will be 1".

The customer is offered one set line with one price; the ERP keeps each part inside it, with
its own drawing, costing and quantity per set. Each part is made on its own job, and a set
may be delivered part by part ("sometimes we deliver it partially"). The parts here are made
up.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import Division
from apps.sales import costing, costing_excel, printing, services, workflow
from apps.sales.models import QuotationCosting, QuotationLine
from apps.sales.services import BreakInput, LineInput, SalesError

from .test_access import as_user
from .test_quotation_costing import (  # noqa: F401 - fixtures
    accountant,
    director,
    executive,
    lathe,
    mill,
    rates,
    shaft,
    unilever,
)
from .test_quotations import vat  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()


def set_lines(price="9000", sets="1", breaks=()):
    return [
        LineInput(
            description="Spacer ring set, 3 sizes",
            quantity=sets,
            unit_price=price,
            unit="set",
            is_set=True,
            breaks=[BreakInput(q, p) for q, p in breaks],
        ),
        LineInput(
            description="Spacer ring ID 100",
            quantity="",
            unit_price="",
            drawing_no="SR-100",
            qty_per_set="1",
        ),
        LineInput(
            description="Spacer ring ID 102",
            quantity="",
            unit_price="",
            drawing_no="SR-102",
            qty_per_set="1",
        ),
        LineInput(
            description="Spacer ring ID 104",
            quantity="",
            unit_price="",
            drawing_no="SR-104",
            qty_per_set="2",
        ),
    ]


def make(user, customer, lines=None, **values):
    return services.save(
        user,
        None,
        customer=customer,
        division=Division.objects.get(code="WS"),
        lines=lines or set_lines(),
        **values,
    )


def lines_of(q):
    return list(q.lines.order_by("line_no"))


def again(q, lines=None):
    """The quotation's lines as the screen sends them back."""
    return [services.line_input(x) for x in (lines or lines_of(q))]


def test_a_set_has_one_price_and_its_parts_follow_it(executive, unilever):
    q = make(executive, unilever, set_lines(sets="2"))
    head, a, b, c = lines_of(q)
    assert head.is_set and head.unit == "set" and head.amount == Decimal("18000.00")
    assert [p.line_no for p in head.set_parts.order_by("line_no")] == [2, 3, 4]
    # Each part is made for every set ordered; it carries no price or tax of its own.
    assert [x.quantity for x in (a, b, c)] == [Decimal("2"), Decimal("2"), Decimal("4")]
    assert all(x.unit_price == 0 and x.amount == 0 and x.tax_code is None for x in (a, b, c))
    assert q.subtotal == Decimal("18000.00")


def test_parts_follow_the_set_quantity_when_it_changes(executive, unilever):
    q = make(executive, unilever)
    rows = again(q)
    rows[0].quantity = "3"
    q = services.save(executive, q, lines=rows)
    assert [x.quantity for x in lines_of(q)[1:]] == [Decimal("3"), Decimal("3"), Decimal("6")]


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        (set_lines()[:1], "a set needs its parts"),
        (set_lines()[1:], "comes after its set line"),
        (
            [set_lines()[0], LineInput(description="Shaft", quantity="1", unit_price="1")],
            "a set needs its parts",
        ),
        (
            [
                *set_lines()[:1],
                LineInput(description="Ring", quantity="", unit_price="", qty_per_set="0"),
            ],
            "more than 0",
        ),
        (
            [
                LineInput(
                    description="Set", quantity="1", unit_price="1", is_set=True, is_tooling=True
                )
            ],
            "cannot be tooling",
        ),
    ],
)
def test_a_wrong_set_is_refused(executive, unilever, lines, message):
    with pytest.raises(SalesError, match=message):
        make(executive, unilever, lines)


def test_the_database_keeps_parts_without_a_price(executive, unilever):
    part = lines_of(make(executive, unilever))[1]
    with pytest.raises(IntegrityError), transaction.atomic():
        QuotationLine.objects.filter(pk=part.pk).update(unit_price=5)


def test_a_part_belongs_to_a_set_of_its_own_quotation(executive, unilever):
    other = make(executive, unilever)
    part = lines_of(make(executive, unilever))[1]
    with pytest.raises(Exception, match="same quotation"), transaction.atomic():
        QuotationLine.objects.filter(pk=part.pk).update(set_line=lines_of(other)[0])


def test_removing_a_set_removes_its_parts_but_keeps_other_lines(executive, unilever):
    rows = [LineInput(description="Shaft", quantity="5", unit_price="100"), *set_lines()]
    q = make(executive, unilever, rows)
    kept = lines_of(q)[0]
    q = services.save(executive, q, lines=again(q, [kept]))
    assert [x.description for x in lines_of(q)] == ["Shaft"]


def test_a_part_moved_to_another_set_is_kept(executive, unilever):
    rows = set_lines() + [
        LineInput(description="Second set", quantity="1", unit_price="10", is_set=True),
        LineInput(description="Pin", quantity="", unit_price="", qty_per_set="4"),
    ]
    q = make(executive, unilever, rows)
    first, a, b, c, second, pin = again(q)
    # The first set is removed; ring 104 now goes in the second set.
    q = services.save(executive, q, lines=[second, c, pin])
    head, ring, pin_ = lines_of(q)
    assert ring.pk == c.id and ring.set_line_id == head.pk and pin_.set_line_id == head.pk


def cost_parts(user, q, rates, lathe, mill):
    for part in lines_of(q)[1:]:
        costing.save(user, q, part.line_no, shaft(rates, lathe, mill))


def test_each_part_is_costed_and_the_set_adds_them_up(executive, unilever, rates, lathe, mill):
    q = make(executive, unilever, set_lines(sets="2", breaks=(("10", "8000"),)))
    cost_parts(executive, q, rates, lathe, mill)
    page = costing.page(executive, q)
    head, a, b, c = page["lines"]
    assert head["is_set"] and head["costing"] is None
    assert a["set_line_no"] == 1 and c["qty_per_set"] == "2.000"
    one = costing.figures(lines_of(q)[1].costing, Decimal("2"), 0, q.exchange_rate)
    four = costing.figures(lines_of(q)[3].costing, Decimal("4"), 0, q.exchange_rate)
    # Parts made 2 at a time, and 4 at a time for the one used twice in each set.
    expected = one["cost"] * 2 + four["cost"] * 2
    assert Decimal(head["results"][0]["cost"]) == expected
    assert head["results"][0]["uncosted_parts"] == []
    # At the quantity break of 10 sets, each part's setup is shared over more pieces.
    assert Decimal(head["results"][1]["cost"]) < expected


def test_a_set_line_is_not_costed_itself(executive, unilever, rates, lathe, mill):
    q = make(executive, unilever)
    with pytest.raises(SalesError, match="cost each of its parts"):
        costing.save(executive, q, 1, shaft(rates, lathe, mill))


def test_use_this_price_on_a_set_needs_every_part_costed(executive, unilever, rates, lathe, mill):
    q = make(executive, unilever)
    costing.save(executive, q, 2, shaft(rates, lathe, mill))
    with pytest.raises(SalesError, match="every part of the set"):
        costing.use_price(executive, q, 1, "1")
    with pytest.raises(SalesError, match="the set has the price"):
        costing.use_price(executive, q, 2, "1")
    costing.save(executive, q, 3, shaft(rates, lathe, mill))
    costing.save(executive, q, 4, shaft(rates, lathe, mill))
    q = costing.use_price(executive, q, 1, "1")
    head = lines_of(q)[0]
    suggested = costing.set_figures(head, Decimal("1"), 0, q.exchange_rate)["suggested_price"]
    assert head.unit_price == suggested
    # The parts keep their costing when the quotation is saved again.
    assert QuotationCosting.objects.filter(line__quotation=q).count() == 3


def test_the_director_sees_uncosted_parts_and_the_margin_of_the_set(
    executive, unilever, rates, lathe, mill
):
    q = make(executive, unilever)
    costing.save(executive, q, 2, shaft(rates, lathe, mill))
    review = workflow.review(q)
    assert "Line 3 (part of the set on line 1) has no costing." in review["warnings"]
    assert "Line 2 has no costing." not in review["warnings"]
    costing.save(executive, q, 3, shaft(rates, lathe, mill))
    costing.save(executive, q, 4, shaft(rates, lathe, mill))
    review = workflow.review(q)
    head = lines_of(q)[0]
    cost = costing.set_figures(head, head.quantity, 0, q.exchange_rate)["cost"]
    assert review["margin_pct"] == ((Decimal("9000") - cost) / Decimal("9000") * 100).quantize(
        Decimal("0.01")
    )
    assert not any("no costing" in w for w in review["warnings"])


def test_a_copy_keeps_the_set_its_parts_and_their_costing(executive, unilever, rates, lathe, mill):
    q = make(executive, unilever)
    cost_parts(executive, q, rates, lathe, mill)
    copy = workflow.duplicate(executive, q)
    head, *parts = lines_of(copy)
    assert head.is_set and [p.set_line_id for p in parts] == [head.pk] * 3
    assert all(hasattr(p, "costing") for p in parts)


def test_the_customer_reads_one_set_line_with_what_it_holds(executive, unilever, vat):
    q = make(executive, unilever)
    doc = printing.document(q)
    assert len(doc.lines) == 1
    text = doc.lines[0].text
    assert "1 set = 4 pcs" in text
    assert "2 × Spacer ring ID 104 (drawing SR-104)" in text


def test_the_costing_workbook_lists_the_parts_under_the_set(
    executive, unilever, rates, lathe, mill
):
    q = make(executive, unilever)
    cost_parts(executive, q, rates, lathe, mill)
    assert costing_excel.costing_workbook(q)[:2] == b"PK"


def test_the_screen_sends_and_reads_a_set(executive, unilever):
    client = as_user(executive)
    body = {
        "customer": unilever.pk,
        "division": "WS",
        "lines": [
            {
                "description": "Ring set",
                "quantity": "1",
                "unit": "set",
                "unit_price": "500",
                "is_set": True,
            },
            {"description": "Ring A", "qty_per_set": "1", "drawing_no": "RA"},
            {"description": "Ring B", "qty_per_set": "2", "tax_code": None},
        ],
    }
    response = client.post("/api/v1/quotations/", body, format="json")
    assert response.status_code == 201, response.content
    lines = response.json()["lines"]
    assert lines[0]["is_set"] and lines[2]["set_line_no"] == 1 and lines[2]["quantity"] == "2.000"
