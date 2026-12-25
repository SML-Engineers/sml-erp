# ruff: noqa: F811 - the fixtures of test_quotation_costing are imported and used by name
"""Workshop quotations from drawings (owner, 24 Dec 2026).

Machine sizes, labour roles with dated hourly rates (kept by the Accountant), raw material
and bought-in items from the quotation maker's Excel list, labour on the costing, DWG and
DXF drawings, Claude's proposal from the drawing (checked by a person before it is used)
and the costing workbook in Excel.
"""

import io
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.db.utils import DatabaseError
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from apps.core.models import Division
from apps.masters import costing_rates
from apps.masters.models import LabourRate, LabourRole, Machine, Section
from apps.masters.services import MastersError
from apps.sales import costing, costing_excel, drawing_analysis, services, workflow
from apps.sales.costing import CostingInput, LabourInput, MaterialItemInput
from apps.sales.models import (
    DrawingAnalysis,
    Quotation,
    QuotationCostingLabour,
    QuotationCostingMaterialItem,
)
from apps.sales.services import LineInput, SalesError

from .test_access import as_user, person
from .test_quotation_costing import (  # noqa: F401 - fixtures
    accountant,
    executive,
    lathe,
    memory_storage,
    mill,
    other_executive,
    quotation,
    rates,
    shaft,
    unilever,
)
from .test_quotations import vat  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()
TOMORROW = TODAY + timedelta(days=1)
PDF = b"%PDF-1.4 a drawing"
DWG = b"AC1032\x00\x00 a drawing"
DXF = b"  0\r\nSECTION\r\n  2\r\nHEADER\r\n"


@pytest.fixture
def fitter(accountant):
    role = costing_rates.create_labour_role(accountant, {"code": "FIT", "name": "Fitter"})
    costing_rates.add_labour_rate(accountant, role, effective_from=TODAY, rate="1000")
    return role


@pytest.fixture
def costed(executive, unilever, rates, lathe, mill, fitter):
    """The shaft of the machining costing tests, with an Excel list of materials and a
    fitter's time added."""
    q = quotation(executive, unilever)
    costing.save(executive, q, 1, with_extras(shaft(rates, lathe, mill), fitter))
    return q


def with_extras(data: CostingInput, fitter) -> CostingInput:
    data.material_items = [
        MaterialItemInput("Bearing 6205", "1", "675", unit="nos"),
        MaterialItemInput("Plate cutting", "1", "5000", per_order=True),
    ]
    data.labour = [
        LabourInput(fitter, "0.5", "Press bearing"),
        LabourInput(fitter, "2", "Assemble fixture", per_order=True),
    ]
    return data


def first(q):
    line = q.lines.get(line_no=1)
    return costing.results(line.costing, line, q.exchange_rate)[0]


# --- Labour roles and rates --------------------------------------------------------------


def test_the_accountant_keeps_labour_roles_and_dated_rates(accountant, fitter):
    assert costing_rates.labour_rate_on(fitter, TODAY) == Decimal("1000.00")
    costing_rates.add_labour_rate(accountant, fitter, effective_from=TOMORROW, rate="1100")
    assert costing_rates.labour_rate_on(fitter, TODAY) == Decimal("1000.00")
    assert costing_rates.labour_rate_on(fitter, TOMORROW) == Decimal("1100.00")


def test_sales_staff_cannot_change_labour_rates(executive, fitter):
    with pytest.raises(MastersError, match="Only the Accountant"):
        costing_rates.add_labour_rate(executive, fitter, effective_from=TOMORROW, rate="1")
    response = as_user(executive).post(
        "/api/v1/costing/labour-roles/", {"code": "HLP", "name": "Helper"}, format="json"
    )
    assert response.status_code == 403
    # They can read them, for costing.
    listed = as_user(executive).get("/api/v1/costing/labour-roles/")
    assert listed.status_code == 200
    assert listed.json()[0]["current_rate"] == "1000.00"


def test_a_labour_rate_in_force_is_never_changed_or_removed(accountant, fitter):
    rate = fitter.rates.get()
    with pytest.raises(MastersError, match="already in force"):
        costing_rates.remove_labour_rate(accountant, rate, "wrong")
    with pytest.raises(DatabaseError, match="cannot be changed"), transaction.atomic():
        LabourRate.objects.filter(pk=rate.pk).update(rate=Decimal("1"))
    with pytest.raises(MastersError, match="in the past|today or later"):
        costing_rates.add_labour_rate(
            accountant, fitter, effective_from=TODAY - timedelta(days=1), rate="900"
        )


def test_the_accountant_adds_a_role_and_rate_through_the_api(accountant):
    client = as_user(accountant)
    made = client.post(
        "/api/v1/costing/labour-roles/", {"code": "wld", "name": "Welder"}, format="json"
    )
    assert made.status_code == 201, made.json()
    role_id = made.json()["id"]
    assert made.json()["code"] == "WLD"
    rate = client.post(
        f"/api/v1/costing/labour-roles/{role_id}/rates/",
        {"effective_from": TOMORROW.isoformat(), "rate": "1250.50"},
        format="json",
    )
    assert rate.status_code == 201, rate.json()
    assert client.get(f"/api/v1/costing/labour-roles/{role_id}/rates/").json()[0]["rate"] == (
        "1250.50"
    )


def test_a_used_labour_role_keeps_its_code(costed, fitter):
    fitter.refresh_from_db()
    assert fitter.first_used_at is not None
    with pytest.raises(DatabaseError, match="code cannot change"), transaction.atomic():
        LabourRole.objects.filter(pk=fitter.pk).update(code="FIT2")


# --- Machine sizes -----------------------------------------------------------------------


def test_a_workshop_machine_keeps_its_largest_work_size():
    admin = person("admin@sml.lk", "system_admin", all_divisions=True)
    response = as_user(admin).post(
        "/api/v1/settings/machines/",
        {
            "code": "C-LAT-09",
            "name": "CNC lathe",
            "section": "C-LAT",
            "max_diameter_mm": "300",
            "max_length_mm": "750.5",
            "capabilities": "CNC 2-axis, threading",
        },
        format="json",
    )
    assert response.status_code == 201, response.json()
    saved = Machine.objects.get(code="C-LAT-09")
    assert (saved.max_diameter_mm, saved.max_length_mm) == (Decimal("300.0"), Decimal("750.5"))
    assert response.json()["capabilities"] == "CNC 2-axis, threading"
    refused = as_user(admin).patch(
        f"/api/v1/settings/machines/{saved.pk}/", {"max_height_mm": "-1"}, format="json"
    )
    assert refused.status_code == 400 and "negative" in refused.json()["detail"]


# --- Material items and labour on the costing --------------------------------------------


def test_material_items_and_labour_are_added_to_the_cost(costed):
    at_10 = first(costed)
    # 1 bearing at 675 a piece, and plate cutting 5,000 for the order ÷ 10 pieces.
    assert at_10["material_items"] == Decimal("1175.00")
    # 0.5 h a piece and 2 h for the order ÷ 10, at LKR 1,000 an hour.
    assert at_10["labour"] == Decimal("700.00")
    # The machining costing's own direct cost was 2,153.28 (test_quotation_costing).
    assert at_10["direct_cost"] == Decimal("2153.28") + Decimal("1875.00")
    assert at_10["overhead"] == Decimal("604.24")  # 15% of 4,028.28
    assert at_10["cost"] == Decimal("4632.52")


def test_the_labour_rate_is_kept_from_the_quotation_date(costed, accountant, fitter):
    saved = costed.lines.get().costing
    assert [x.rate for x in saved.labour.all()] == [Decimal("1000.00")] * 2
    costing_rates.add_labour_rate(accountant, fitter, effective_from=TOMORROW, rate="5000")
    assert first(costed)["labour"] == Decimal("700.00")


@pytest.mark.parametrize(
    "change, message",
    [
        ({"labour": [LabourInput(None, "1")]}, "choose the kind of labour"),
        ({"labour": "no-rate"}, "has no hourly rate"),
        ({"labour": "fitter-0"}, "more than 0"),
        ({"material_items": [MaterialItemInput("", "1", "5")]}, "say what it is"),
        ({"material_items": [MaterialItemInput("Bolt", "1", "1.234")]}, "2 decimal places"),
        ({"material_items": [MaterialItemInput("Bolt", "0", "5")]}, "more than 0"),
    ],
)
def test_labour_and_items_must_be_valid(
    executive, unilever, rates, lathe, mill, fitter, accountant, change, message
):
    q = quotation(executive, unilever)
    data = shaft(rates, lathe, mill)
    if change.get("labour") == "no-rate":
        helper = costing_rates.create_labour_role(accountant, {"code": "HLP", "name": "Helper"})
        change = {"labour": [LabourInput(helper, "1")]}
    elif change.get("labour") == "fitter-0":
        change = {"labour": [LabourInput(fitter, "0")]}
    for key, value in change.items():
        setattr(data, key, value)
    with pytest.raises(SalesError, match=message):
        costing.save(executive, q, 1, data)


def test_items_and_labour_cannot_change_after_the_draft(costed):
    Quotation.objects.filter(pk=costed.pk).update(status="awaiting_approval")
    saved = costed.lines.get().costing
    with pytest.raises(DatabaseError, match="make a revision"), transaction.atomic():
        QuotationCostingLabour.objects.filter(costing=saved).update(hours=Decimal("9"))
    with pytest.raises(DatabaseError, match="make a revision"), transaction.atomic():
        QuotationCostingMaterialItem.objects.filter(costing=saved).delete()


def test_a_copy_of_the_quotation_keeps_items_and_labour(costed, executive):
    copy = workflow.duplicate(executive, costed)
    saved = copy.lines.get().costing
    assert [i.description for i in saved.material_items.all()] == ["Bearing 6205", "Plate cutting"]
    assert [x.hours for x in saved.labour.all()] == [Decimal("0.500"), Decimal("2.000")]


# --- Supplier prices for each enquiry (owner, 25 Dec 2026) --------------------------------
# Raw material is priced from the suppliers' quotations for each customer enquiry: per unit,
# or one total for the order, with who quoted, their number and date, and their quotation
# attached as an internal file.


def supplier_quote(executive, q, name="lanka-steel-Q882.pdf"):
    record, _ = services.add_file(executive, q, SimpleUploadedFile(name, PDF), supplier_quote=True)
    return record


def test_a_supplier_total_for_the_order_is_shared_over_the_quantity(
    executive, unilever, rates, lathe, mill
):
    q = quotation(executive, unilever)  # 10 pieces
    file = supplier_quote(executive, q)
    data = shaft(rates, lathe, mill)
    data.material_items = [
        MaterialItemInput(
            "MS plate 10 mm, cut to size",
            "",  # the quantity is information only for a total
            "18500",
            price_basis="total",
            supplier_name="Lanka Steel (not in the supplier list yet)",
            supplier_ref="Q-882",
            supplier_quote_date="2026-12-24",
            supplier_file=file.pk,
        ),
        MaterialItemInput("Bearing 6205", "2", "675", unit="nos", supplier_name="Bearing House"),
    ]
    costing.save(executive, q, 1, data)
    # 18,500 ÷ 10 pieces + 2 × 675 a piece.
    assert first(q)["material_items"] == Decimal("1850.00") + Decimal("1350.00")
    item = q.lines.get().costing.material_items.get(seq=1)
    assert (item.price_basis, item.quantity, item.per_order) == ("total", Decimal("1"), True)
    assert (item.supplier_ref, str(item.supplier_quote_date)) == ("Q-882", "2026-12-24")
    assert item.supplier_file == file
    shown = as_user(executive).get(f"/api/v1/quotations/{q.pk}/costing/").json()
    row = shown["lines"][0]["costing"]["material_items"][0]
    assert row["supplier_file"] == {"id": file.pk, "name": "lanka-steel-Q882.pdf"}
    assert row["price_basis"] == "total"


def test_only_a_supplier_quotation_of_this_quotation_can_back_a_price(
    executive, unilever, rates, lathe, mill
):
    q = quotation(executive, unilever)
    drawing, _ = services.add_file(executive, q, SimpleUploadedFile("UL-1.pdf", PDF))
    data = shaft(rates, lathe, mill)
    data.material_items = [MaterialItemInput("Plate", "1", "100", supplier_file=drawing.pk)]
    with pytest.raises(SalesError, match="not one of this quotation's"):
        costing.save(executive, q, 1, data)


def test_a_supplier_quotation_never_goes_to_the_customer_or_to_claude(
    executive, unilever, claude, lathe, mill, fitter
):
    q = quotation(executive, unilever)
    services.add_file(executive, q, SimpleUploadedFile("UL-1.pdf", PDF), line_no=1)
    internal = supplier_quote(executive, q)
    assert [f.file_name for f in drawing_analysis._line_files(q, 1)] == ["UL-1.pdf"]
    from apps.sales import quotation_email

    with pytest.raises(SalesError, match="never a supplier's quotation"):
        quotation_email.chosen_files(q, [internal.pk])
    shown = as_user(executive).get(f"/api/v1/quotations/{q.pk}/").json()
    assert [f["is_supplier_quote"] for f in shown["files"]] == [False, True]


def test_a_revision_keeps_the_supplier_prices_and_their_quotation(
    executive, unilever, rates, lathe, mill
):
    q = quotation(executive, unilever)
    file = supplier_quote(executive, q)
    data = shaft(rates, lathe, mill)
    data.material_items = [
        MaterialItemInput("Plate", "1", "100", supplier_ref="Q-1", supplier_file=file.pk)
    ]
    costing.save(executive, q, 1, data)
    copy = workflow.duplicate(executive, q)
    item = copy.lines.get().costing.material_items.get()
    assert item.supplier_ref == "Q-1"
    assert item.supplier_file.quotation == copy and item.supplier_file.is_supplier_quote


def test_the_costing_page_offers_the_labour_roles_and_shows_the_rows(costed, executive):
    page = as_user(executive).get(f"/api/v1/quotations/{costed.pk}/costing/").json()
    assert page["labour_roles"] == [
        {"id": page["labour_roles"][0]["id"], "code": "FIT", "name": "Fitter", "rate": "1000.00"}
    ]
    body = page["lines"][0]["costing"]
    assert body["labour"][1]["per_order"] is True
    assert body["material_items"][0]["unit_cost"] == "675.00"
    assert page["lines"][0]["results"][0]["labour"] == "700.00"
    assert page["drawing_analysis"] is False


def test_labour_and_items_are_saved_through_the_api(
    executive, unilever, rates, lathe, mill, fitter
):
    q = quotation(executive, unilever)
    response = as_user(executive).put(
        f"/api/v1/quotations/{q.pk}/costing/1/",
        {
            "material": rates.pk,
            "size_a_mm": "50",
            "length_mm": "100",
            "operations": [{"machine": lathe.pk, "minutes": "12"}],
            "labour": [{"role": fitter.pk, "hours": "1.5", "description": "Fit"}],
            "material_items": [
                {"description": "Bolt M10", "quantity": "4", "unit": "nos", "unit_cost": "35"}
            ],
        },
        format="json",
    )
    assert response.status_code == 200, response.json()
    results = response.json()["lines"][0]["results"][0]
    assert (results["labour"], results["material_items"]) == ("1500.00", "140.00")


# --- The Excel material list -------------------------------------------------------------


def test_the_template_reads_back_as_material_items():
    items = costing_excel.read_material_list(costing_excel.material_template())
    assert [i["description"] for i in items] == [
        "MS round bar EN8",
        "Hex bolt",
        "MS plate 10 mm, cut to size",
    ]
    assert items[0] == {
        "description": "MS round bar EN8",
        "specification": "Dia 60 x 120 mm",
        "quantity": "1.500",
        "unit": "kg",
        "unit_cost": "450.00",
        "per_order": False,
        "price_basis": "unit",
        "supplier_name": "Lanka Steel",
        "supplier_ref": "Q-881",
        "supplier_quote_date": "2026-12-24",
    }
    # A supplier's total for the whole order is shared over the quantity.
    assert (items[2]["price_basis"], items[2]["unit_cost"], items[2]["per_order"]) == (
        "total",
        "18500.00",
        True,
    )


def workbook(rows) -> bytes:
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_a_list_with_its_own_headings_and_excel_floats_is_read_exactly():
    content = workbook(
        [
            ["Job 45 materials"],
            ["Item", "Qty", "Rate", "Unit"],
            ["Steel plate", 0.1 + 0.2, 1250.5, "kg"],
            [None, None, None, None],
            ["Washers", "10", "2.50", "nos"],
        ]
    )
    items = costing_excel.read_material_list(content)
    assert [(i["quantity"], i["unit_cost"]) for i in items] == [
        ("0.300", "1250.50"),
        ("10.000", "2.50"),
    ]


@pytest.mark.parametrize(
    "rows, message",
    [
        ([["Name", "Amount"], ["x", 1]], "heading row"),
        ([["Description", "Quantity", "Unit cost"], ["Plate", "lots", 5]], 'not "lots"'),
        ([["Description", "Quantity", "Unit cost"], ["Plate", 1, 5.123]], "2 decimal places"),
        ([["Description", "Quantity", "Unit cost"], ["Plate", 1, -5]], "negative"),
        ([["Description", "Quantity", "Unit cost"], [None, 1, 5]], "Row 2: say what"),
        ([["Description", "Quantity", "Unit cost"]], "no rows"),
    ],
)
def test_a_wrong_material_list_is_refused(rows, message):
    with pytest.raises(SalesError, match=message):
        costing_excel.read_material_list(workbook(rows))


def test_the_material_list_is_read_through_the_api(executive, other_executive, unilever):
    q = quotation(executive, unilever)
    url = f"/api/v1/quotations/{q.pk}/costing/1/material-list/"
    upload = SimpleUploadedFile("materials.xlsx", costing_excel.material_template())
    response = as_user(executive).post(url, {"file": upload}, format="multipart")
    assert response.status_code == 200, response.json()
    assert len(response.json()["items"]) == 3
    not_excel = as_user(executive).post(
        url, {"file": SimpleUploadedFile("x.xlsx", b"nope")}, format="multipart"
    )
    assert "not an Excel workbook" in not_excel.json()["detail"]
    template = as_user(executive).get("/api/v1/quotations/costing/material-template/")
    assert template.status_code == 200
    assert template["Content-Type"].startswith("application/vnd.openxmlformats")


# --- The costing workbook ----------------------------------------------------------------


def test_the_costing_workbook_has_the_offer_and_every_line(costed, executive):
    response = as_user(executive).get(f"/api/v1/quotations/{costed.pk}/costing/excel/")
    assert response.status_code == 200
    assert f"{costed.number}-Rev0-costing.xlsx" in response["Content-Disposition"]
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["Offer", "Costing summary", "Line 1"]
    offer = book["Offer"]
    assert "INTERNAL" in offer["A2"].value
    values = [c for row in offer.iter_rows(values_only=True) for c in row if c is not None]
    assert "Shaft, EN8, turned and milled" in values
    summary = [row for row in book["Costing summary"].iter_rows(values_only=True) if row[0] == 1]
    assert len(summary) == 2  # the line's quantity and its quantity break
    line = [c for row in book["Line 1"].iter_rows(values_only=True) for c in row if c]
    assert "Bearing 6205" in line and "FIT Fitter" in line


def test_the_offer_sheet_reads_like_the_quotation(executive, unilever, rates, lathe, mill, vat):
    """Owner's test, 25 Dec 2026: taxes one by one as on the quotation page, one total for an
    LKR quotation and no exchange rate, "40" not "40.", and "Markup" as on the page."""
    from apps.accounting.models import TaxCode

    q = services.save(
        executive,
        None,
        customer=unilever,
        division=Division.objects.get(code="WS"),
        lines=[
            LineInput(
                description="Knob",
                quantity="40",
                unit_price="1000",
                tax_code=TaxCode.objects.get(code="VAT-SSCL"),
            )
        ],
    )
    costing.save(executive, q, 1, shaft(rates, lathe, mill))
    book = load_workbook(io.BytesIO(costing_excel.costing_workbook(q)))
    offer = book["Offer"]
    labels = {row[8]: row[9] for row in offer.iter_rows(values_only=True) if row[8]}
    assert labels["SSCL 2.5%"] == 1000 and labels["VAT 18%"] == 7380
    assert "Taxes" not in labels and "Total in LKR" not in labels
    assert labels["Total (LKR)"] == 48380
    firsts = [row[0] for row in offer.iter_rows(values_only=True)]
    assert "Exchange rate" not in firsts
    quantity = next(c for row in offer.iter_rows() for c in row if c.value == 40)
    assert quantity.number_format == "#,##0"
    summary = [c for row in book["Costing summary"].iter_rows(values_only=True) for c in row]
    assert "Markup" in summary and "Margin" not in summary
    line = [c for row in book["Line 1"].iter_rows(values_only=True) for c in row]
    assert "Markup % on cost" in line


def test_only_those_who_see_the_costing_get_the_workbook(costed, other_executive):
    response = as_user(other_executive).get(f"/api/v1/quotations/{costed.pk}/costing/excel/")
    assert response.status_code in (403, 404)


# --- DWG and DXF drawings ----------------------------------------------------------------


@pytest.mark.parametrize(
    "content, kind", [(DWG, "image/vnd.dwg"), (DXF, "image/vnd.dxf"), (PDF, "application/pdf")]
)
def test_autocad_drawings_can_be_attached(executive, unilever, content, kind):
    q = quotation(executive, unilever)
    record, _warnings = services.add_file(
        executive, q, SimpleUploadedFile("part", content), line_no=1
    )
    assert record.content_type == kind


# --- Claude's proposal from the drawing ----------------------------------------------------

PROPOSAL = {
    "summary": "Turn from bar on the CNC lathe, then mill two flats.",
    "part": {
        "description": "Stepped shaft",
        "material": "EN8",
        "overall_size": "dia 48 x 100",
        "critical_features": "dia 25 h7, Ra 1.6",
    },
    "operations": [
        {
            "machine_code": "C-LAT-01",
            "description": "Face, turn, chamfer",
            "setup_hours": "1.5",
            "minutes_per_piece": "14",
            "reason": "Fits a 300 mm lathe.",
        },
        {
            "machine_code": "m-mil-01",
            "description": "Mill flats",
            "setup_hours": "0.5",
            "minutes_per_piece": "6.25",
            "reason": "",
        },
        {
            "machine_code": "X-GRIND-99",
            "description": "Grind",
            "setup_hours": "1",
            "minutes_per_piece": "5",
            "reason": "",
        },
        {
            "machine_code": "C-LAT-01",
            "description": "Part off",
            "setup_hours": "0",
            "minutes_per_piece": "about 2",
            "reason": "",
        },
    ],
    "labour": [
        {"role_code": "FIT", "description": "Deburr", "hours": "0.2", "per_order": False},
        {"role_code": "WLD", "description": "Weld", "hours": "1", "per_order": True},
    ],
    "assumptions": ["Tolerances not shown are ±0.1 mm."],
    "questions": ["Is heat treatment needed?"],
    "warnings": [],
}


@pytest.fixture
def claude(settings, monkeypatch):
    """Claude set up on the server, answering with PROPOSAL; the background job runs at
    once. Nothing reaches the internet."""
    settings.ANTHROPIC_API_KEY = "test-key"
    asked = []

    def answer(analysis, facts):
        asked.append(facts)
        return PROPOSAL, 1200, 800

    monkeypatch.setattr(drawing_analysis, "call_claude", answer)
    from apps.sales import tasks

    monkeypatch.setattr(tasks.analyse_drawing, "delay", drawing_analysis.run)
    return asked


@pytest.fixture
def drawn(executive, unilever, lathe, mill, fitter):
    q = quotation(executive, unilever)
    services.add_file(executive, q, SimpleUploadedFile("UL-1.pdf", PDF), line_no=1)
    return q


def ask(user, q, line_no=1, instructions="", **choice):
    return as_user(user).post(
        f"/api/v1/quotations/{q.pk}/costing/{line_no}/drawing-analysis/",
        {"instructions": instructions, **choice},
        format="json",
    )


def test_without_an_api_key_nothing_is_sent(drawn, executive, settings):
    settings.ANTHROPIC_API_KEY = ""
    response = ask(executive, drawn)
    assert response.status_code == 400
    assert "not set up" in response.json()["detail"]
    assert not DrawingAnalysis.objects.exists()


def test_claude_proposes_operations_and_labour_that_the_costing_can_use(
    drawn, executive, claude, django_capture_on_commit_callbacks, lathe, mill
):
    with django_capture_on_commit_callbacks(execute=True):
        response = ask(executive, drawn, instructions="Customer supplies the bar.")
    assert response.status_code == 202, response.json()
    analysis = DrawingAnalysis.objects.get()
    assert analysis.status == "done"
    assert (analysis.input_tokens, analysis.output_tokens) == (1200, 800)
    result = analysis.result
    # Known machines kept, with their ids for the costing page; numbers exact, as text.
    assert [(op["machine"]["code"], op["minutes"]) for op in result["operations"]] == [
        ("C-LAT-01", "14.000"),
        ("M-MIL-01", "6.250"),
    ]
    assert result["setup_hours"] == "2.00"
    assert result["labour"] == [
        {
            "role": {"id": result["labour"][0]["role"]["id"], "code": "FIT", "name": "Fitter"},
            "description": "Deburr",
            "hours": "0.200",
            "per_order": False,
        }
    ]
    # Nothing left out silently.
    joined = " ".join(result["warnings"])
    assert "X-GRIND-99" in joined and "no usable minutes" in joined and "WLD" in joined
    # Claude was told the machines with their sizes, and the labour roles, not the rates.
    facts = claude[0]
    assert [m["code"] for m in facts["machines"]] == ["C-LAT-01", "M-MIL-01"]
    assert "rate" not in facts["machines"][0]
    assert facts["labour_roles"][0]["code"] == "FIT"
    # The costing is not touched: a person loads the proposal and saves it.
    assert not hasattr(drawn.lines.get(), "costing")
    shown = (
        as_user(executive).get(f"/api/v1/quotations/{drawn.pk}/costing/1/drawing-analysis/").json()
    )
    assert shown["analysis"]["result"]["questions"] == ["Is heat treatment needed?"]
    assert shown["analysis"]["instructions"] == "Customer supplies the bar."


STOCK = {
    "kind": "stock",
    "material_code": "EN8",
    "description": "Round bar for the head",
    "grade": "",
    "stock_form": "round_bar",
    "size_a_mm": "55",
    "size_b_mm": "",
    "length_mm": "30",
    "cutting_allowance_mm": "3",
    "weight_kg": "9.9",
    "quantity": "",
    "unit": "",
    "per_order": False,
}


def test_the_maker_chooses_cnc_machines_and_claude_keeps_to_them(
    drawn, executive, claude, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        response = ask(executive, drawn, control="cnc")
    assert response.status_code == 202, response.json()
    # Claude is offered only the CNC machines, and told the choice.
    facts = claude[0]
    assert [m["code"] for m in facts["machines"]] == ["C-LAT-01"]
    assert facts["machines_chosen_for_this_job"] == "CNC machines only"
    # A manual machine in the answer is left out, with a warning, not used.
    analysis = DrawingAnalysis.objects.get()
    assert [op["machine"]["code"] for op in analysis.result["operations"]] == ["C-LAT-01"]
    joined = " ".join(analysis.result["warnings"])
    assert "M-MIL-01, which is not among the machines chosen for this job" in joined
    # The choice is kept with the reading and shown with it.
    assert analysis.machine_choice == {"control": "cnc", "sections": []}
    shown = (
        as_user(executive).get(f"/api/v1/quotations/{drawn.pk}/costing/1/drawing-analysis/").json()
    )
    assert shown["analysis"]["machine_choice"]["text"] == "CNC machines only"
    assert {(s["name"], s["category"]) for s in shown["sections"]} == {
        ("CNC Lathe", "cnc"),
        ("Manual Milling", "manual"),
    }


def test_the_maker_can_tick_particular_machine_types(
    drawn, executive, claude, django_capture_on_commit_callbacks
):
    milling = Section.objects.get(code="M-MIL")
    with django_capture_on_commit_callbacks(execute=True):
        response = ask(executive, drawn, sections=[milling.pk])
    assert response.status_code == 202, response.json()
    assert [m["code"] for m in claude[0]["machines"]] == ["M-MIL-01"]
    assert claude[0]["machines_chosen_for_this_job"] == (
        "CNC or manual machines; only these machine types: Manual Milling"
    )
    result = DrawingAnalysis.objects.get().result
    assert [op["machine"]["code"] for op in result["operations"]] == ["M-MIL-01"]


def test_a_choice_of_machines_that_cannot_be_met_is_refused(drawn, executive, claude):
    milling = Section.objects.get(code="M-MIL")
    lathes = Section.objects.get(code="C-LAT")
    response = ask(executive, drawn, control="cnc", sections=[milling.pk])
    assert response.status_code == 400
    assert "Manual Milling is a Manual section" in response.json()["detail"]
    # A section with no working machine of this division cannot be chosen.
    empty = Section.objects.get(code="M-LAT")
    response = ask(executive, drawn, sections=[empty.pk])
    assert response.status_code == 400
    assert "Choose machine types from the list" in response.json()["detail"]
    response = ask(executive, drawn, control="robot")
    assert response.status_code == 400
    # A section not yet set as CNC or manual is never guessed: CNC only finds no machine.
    lathes.category = ""
    lathes.save(update_fields=["category"])
    response = ask(executive, drawn, control="cnc")
    assert response.status_code == 400
    assert "No working machine" in response.json()["detail"]
    assert not DrawingAnalysis.objects.exists()


def test_the_material_is_weighed_by_the_erp_and_left_for_the_supplier_price(
    drawn, executive, rates, claude, django_capture_on_commit_callbacks, monkeypatch
):
    proposal = {
        **PROPOSAL,
        "materials": [
            STOCK,
            # Not in Costing rates: Claude's weight is kept, the price is left to the maker.
            {**STOCK, "material_code": "", "description": "MS pin bar dia 4", "weight_kg": "0.004"},
            {
                **STOCK,
                "kind": "part",
                "material_code": "",
                "description": "Bolt M10",
                "quantity": "4",
                "unit": "nos",
            },
            {
                **STOCK,
                "material_code": "",
                "description": "Mystery",
                "size_a_mm": "",
                "weight_kg": "",
            },
        ],
        "labour_without_role": ["Weld the pin to the head: about 3 min per piece"],
    }
    monkeypatch.setattr(drawing_analysis, "call_claude", lambda a, f: (proposal, 1, 1))
    with django_capture_on_commit_callbacks(execute=True):
        ask(executive, drawn)
    result = DrawingAnalysis.objects.get().result
    en8, pin, bolt = result["materials"]
    kg = costing.stock_weight(
        "round_bar", Decimal("7.850"), Decimal(55), None, Decimal(30), Decimal(3)
    )
    # Weighed from the size, the density and the cutting allowance, not Claude's 9.9 kg.
    assert en8["quantity"] == str(kg.quantize(Decimal("0.001")))
    # Owner, 25 Dec 2026: the price comes from this enquiry's supplier quotation; Costing
    # rates is only a reference.
    assert (en8["unit"], en8["unit_cost"], en8["reference_cost"]) == ("kg", "", "450.00")
    assert "not a supplier quotation for this enquiry" in en8["note"]
    assert en8["description"] == "EN8 EN8 steel bar"
    assert "33 mm long per piece (with 3 mm cutting allowance)" in en8["specification"]
    assert (pin["quantity"], pin["unit_cost"]) == ("0.004", "")
    assert "supplier's quotation" in pin["note"] and "estimated by Claude" in pin["note"]
    assert (bolt["quantity"], bolt["unit"], bolt["unit_cost"]) == ("4.000", "nos", "")
    assert any("Mystery" in w for w in result["warnings"])
    assert result["labour_without_role"] == ["Weld the pin to the head: about 3 min per piece"]


def test_claude_is_told_the_priced_materials_but_not_their_prices(
    drawn, executive, rates, claude, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        ask(executive, drawn)
    assert claude[0]["materials"] == [
        {"code": "EN8", "name": "EN8 steel bar", "form": "Round bar", "grade": ""}
    ]


def test_a_long_description_is_cut_at_a_word_and_kept_whole_in_the_reason(
    drawn, executive, claude, django_capture_on_commit_callbacks, monkeypatch
):
    long = (
        "Head, second side: grip on dia 27 in soft jaws, face the back to 13.5 overall "
        "and 2 mm flange thickness"
    )
    proposal = {**PROPOSAL, "operations": [{**PROPOSAL["operations"][0], "description": long}]}
    monkeypatch.setattr(drawing_analysis, "call_claude", lambda a, f: (proposal, 1, 1))
    with django_capture_on_commit_callbacks(execute=True):
        ask(executive, drawn)
    op = DrawingAnalysis.objects.get().result["operations"][0]
    assert len(op["description"]) <= 100
    assert op["description"].endswith("flange…")
    assert op["reason"].startswith(long)


def test_earlier_readings_are_kept_and_a_copy_links_back_to_them(
    drawn, executive, claude, django_capture_on_commit_callbacks
):
    """Owner, 25 Dec 2026: Claude's earlier readings can be looked at again, and a copy or
    revision of the quotation points back to the readings of the one it came from."""
    with django_capture_on_commit_callbacks(execute=True):
        ask(executive, drawn, instructions="First try")
    with django_capture_on_commit_callbacks(execute=True):
        ask(executive, drawn, instructions="Customer supplies the bar")
    url = f"/api/v1/quotations/{drawn.pk}/costing/1/drawing-analysis/"
    shown = as_user(executive).get(url).json()
    assert shown["analysis"]["instructions"] == "Customer supplies the bar"
    assert [a["instructions"] for a in shown["earlier"]] == ["First try"]
    assert shown["earlier"][0]["result"]["summary"] == PROPOSAL["summary"]
    assert shown["original"] is None

    copy = workflow.duplicate(executive, drawn)
    copied = (
        as_user(executive).get(f"/api/v1/quotations/{copy.pk}/costing/1/drawing-analysis/").json()
    )
    assert copied["analysis"] is None and copied["earlier"] == []
    assert copied["original"] == {"id": drawn.pk, "label": drawn.label}


def test_a_finished_analysis_is_never_changed(
    drawn, executive, claude, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        ask(executive, drawn)
    with pytest.raises(DatabaseError, match="cannot be changed"), transaction.atomic():
        DrawingAnalysis.objects.update(result={})


def test_a_dwg_alone_cannot_be_read(executive, unilever, claude, lathe):
    q = quotation(executive, unilever)
    services.add_file(executive, q, SimpleUploadedFile("part.dwg", DWG), line_no=1)
    response = ask(executive, q)
    assert response.status_code == 400
    assert "print them to PDF" in response.json()["detail"]


def test_a_dwg_beside_the_pdf_is_listed_as_skipped(
    drawn, executive, claude, django_capture_on_commit_callbacks
):
    services.add_file(executive, drawn, SimpleUploadedFile("part.dwg", DWG), line_no=1)
    with django_capture_on_commit_callbacks(execute=True):
        body = ask(executive, drawn).json()["analysis"]
    assert body["files"] == ["UL-1.pdf"]
    assert body["skipped"][0]["file"] == "part.dwg"


def test_only_the_quotation_maker_asks_while_it_is_a_draft(
    drawn, other_executive, executive, claude
):
    assert ask(other_executive, drawn).status_code in (400, 403, 404)
    Quotation.objects.filter(pk=drawn.pk).update(status="awaiting_approval")
    response = ask(executive, drawn)
    assert response.status_code == 400
    assert "while it is a draft" in response.json()["detail"]


def test_moulding_quotations_are_not_read_from_drawings(executive, unilever, claude):
    Section.objects.get(code="IM-MLD")  # the moulding division has moulding sections
    q = services.save(
        executive,
        None,
        customer=unilever,
        division=Division.objects.get(code="IM"),
        lines=[LineInput(description="Cap", quantity="1000", unit_price="5")],
    )
    services.add_file(executive, q, SimpleUploadedFile("cap.pdf", PDF), line_no=1)
    response = ask(executive, q)
    assert response.status_code == 400
    assert "workshop" in response.json()["detail"]


def test_a_failure_is_recorded_in_plain_words(
    drawn, executive, claude, monkeypatch, django_capture_on_commit_callbacks
):
    def fail(analysis, facts):
        raise SalesError("Claude declined to read this drawing.")

    monkeypatch.setattr(drawing_analysis, "call_claude", fail)
    with django_capture_on_commit_callbacks(execute=True):
        ask(executive, drawn)
    analysis = DrawingAnalysis.objects.get()
    assert (analysis.status, analysis.error) == ("failed", "Claude declined to read this drawing.")


def test_one_analysis_at_a_time_for_a_line(drawn, executive, claude):
    # Without running the job, the first stays "working".
    assert ask(executive, drawn).status_code == 202
    second = ask(executive, drawn)
    assert second.status_code == 400 and "still reading" in second.json()["detail"]


def test_the_request_to_claude_carries_the_drawing_and_asks_for_no_prices(drawn, executive):
    analysis = DrawingAnalysis.objects.create(
        quotation=drawn,
        line_no=1,
        model_name="claude-opus-5-6",
        files=[{"id": drawn.files.get().id, "file": "UL-1.pdf"}],
        requested_by=executive,
    )
    blocks = drawing_analysis._content(analysis, drawing_analysis.context(drawn, 1))
    assert blocks[0]["type"] == "document"
    assert blocks[0]["source"]["media_type"] == "application/pdf"
    assert "Plan the machining" in blocks[-1]["text"]
    assert "Never quote a price" in drawing_analysis.SYSTEM
    assert Machine.objects.filter(code="C-LAT-01").exists()
