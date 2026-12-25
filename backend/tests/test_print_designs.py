"""Several named templates per printed document (owner, 25 Dec 2026, as in QuickBooks):
copy, rename, make default, delete (archive) and bring back; printing with the default or
with a template picked when printing; the tax invoice's required boxes in every template."""

# ruff: noqa: F811  (fixtures shared with test_delivery_notes)
import copy

import pytest

from apps.core import print_templates
from apps.core.models import PrintDesign, PrintTemplate
from apps.core.print_templates import TemplateError
from apps.sales import deliveries, delivery_layout, delivery_printing, invoice_layout

from .test_access import as_user, person
from .test_delivery_notes import (  # noqa: F401
    director,
    executive,
    lines,
    memory_storage,
    order,
    stores,
)

pytestmark = pytest.mark.django_db

DOC = "delivery_note"
URL = f"/api/v1/print-templates/{DOC}/"


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


def standard():
    return copy.deepcopy(delivery_layout.STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


def with_text(words):
    layout = standard()
    layout["blocks"].append({"key": "text-1", "x": 0, "y": 250, "w": 182, "h": 6, "text": words})
    return layout


def test_every_document_starts_with_one_default_template_called_main(admin):
    for d in print_templates.documents():
        assert d["templates"] == 1
        main = PrintDesign.objects.get(document=d["document"])
        assert (main.name, main.is_default, main.archived) == ("Main", True, False)


def test_copy_rename_default_delete_and_bring_back(admin, director):
    client = as_user(admin)
    print_templates.save(admin, DOC, with_text("Main words"))
    main = print_templates.default_design(DOC)
    made = client.post(f"{URL}designs/", {"name": "Export", "copy_from": main.pk}, format="json")
    assert made.status_code == 201, made.json()
    page = made.json()
    export = page["design"]["id"]
    assert page["design"]["name"] == "Export" and not page["design"]["is_default"]
    assert block(page["layout"], "text-1")["text"] == "Main words"  # copied
    assert page["history"][0]["note"] == "Copied from Main"
    # Saving the copy leaves the default alone.
    saved = client.post(URL, {"design": export, "layout": with_text("Export words")}, format="json")
    assert saved.status_code == 200, saved.json()
    assert block(print_templates.layout_for(DOC), "text-1")["text"] == "Main words"
    # Same name twice is refused; renaming works.
    again = client.post(f"{URL}designs/", {"name": " export "}, format="json")
    assert again.json() == {"detail": "There is already a template called 'export'."}
    renamed = client.post(f"{URL}designs/{export}/", {"action": "rename", "name": "Export LKR"})
    assert renamed.json()["design"]["name"] == "Export LKR"
    # The default cannot be deleted; make the copy the default first.
    refused = client.post(f"{URL}designs/{main.pk}/", {"action": "archive"})
    assert refused.json() == {
        "detail": "Make another template the default before deleting this one."
    }
    client.post(f"{URL}designs/{export}/", {"action": "make_default"})
    assert block(print_templates.layout_for(DOC), "text-1")["text"] == "Export words"
    assert PrintDesign.objects.filter(document=DOC, is_default=True).count() == 1
    gone = client.post(f"{URL}designs/{main.pk}/", {"action": "archive"})
    assert gone.status_code == 200 and gone.json()["design"]["id"] == export
    assert [c["name"] for c in print_templates.choices(DOC)] == ["Export LKR"]
    # A deleted template keeps its history and can't be changed until brought back.
    with pytest.raises(TemplateError, match="Bring this template back"):
        print_templates.save(admin, DOC, standard(), design_id=main.pk)
    assert PrintTemplate.objects.filter(design=main).count() == 1
    client.post(f"{URL}designs/{main.pk}/", {"action": "bring_back"})
    assert [c["name"] for c in print_templates.choices(DOC)] == ["Export LKR", "Main"]


def test_only_the_admin_and_the_director_manage_templates_but_anyone_sees_the_choices(
    admin, stores
):
    main = print_templates.default_design(DOC)
    for call in (
        lambda: print_templates.copy(stores, DOC, "Mine"),
        lambda: print_templates.rename(stores, DOC, main.pk, "Mine"),
        lambda: print_templates.make_default(stores, DOC, main.pk),
        lambda: print_templates.archive(stores, DOC, main.pk),
    ):
        with pytest.raises(TemplateError, match="Only the Admin and the Director"):
            call()
    assert as_user(stores).post(f"{URL}designs/", {"name": "Mine"}).status_code in (400, 403)
    choices = as_user(stores).get(f"{URL}choices/")
    assert choices.status_code == 200
    assert choices.json() == {"templates": [{"id": main.pk, "name": "Main", "is_default": True}]}
    assert as_user(stores).get("/api/v1/print-templates/nothing/choices/").status_code == 400


def test_a_note_prints_with_the_template_picked_when_printing(admin, order, stores):
    note = deliveries.issue(stores, deliveries.create(stores, order, lines=lines(order, "60")))
    print_templates.save(admin, DOC, with_text("Default words"))
    other = print_templates.copy(admin, DOC, "Other")
    print_templates.save(admin, DOC, with_text("Other words"), design_id=other.pk)
    url = f"/api/v1/delivery-notes/{note.pk}/pdf/"

    def printed(query=""):
        answer = as_user(stores).get(url + query)
        assert answer.status_code == 200
        return b"".join(answer.streaming_content) if answer.streaming else answer.content

    assert b"Default words" in delivery_printing.render(note, compress=False)
    with print_templates.choosing(other.pk):
        assert b"Other words" in delivery_printing.render(note, compress=False)
    assert printed().startswith(b"%PDF") and printed(f"?template={other.pk}").startswith(b"%PDF")
    # Unknown, deleted or another document's template: the default prints.
    invoice_main = print_templates.default_design("tax_invoice")
    print_templates.archive(admin, DOC, other.pk)
    for wrong in (other.pk, invoice_main.pk, 999999, "x"):
        with print_templates.choosing(wrong):
            assert block(print_templates.layout_for(DOC), "text-1")["text"] == "Default words"


@pytest.mark.parametrize("key", ["title", "number", "parties", "supply", "lines", "words"])
def test_no_tax_invoice_template_may_leave_off_a_required_box(admin, key):
    copy_ = print_templates.copy(admin, "tax_invoice", "Export")
    layout = copy.deepcopy(invoice_layout.STANDARD)
    block(layout, key)["hidden"] = True
    with pytest.raises(TemplateError, match="must stay on the document"):
        print_templates.save(admin, "tax_invoice", layout, design_id=copy_.pk)


def _y_of(pdf: bytes, words: str) -> float:
    """The height on the first page (points from the bottom) where these words are drawn."""
    from io import BytesIO

    from pypdf import PdfReader

    found = []

    def visit(text, cm, tm, font, size):
        if words in text:
            found.append(cm[5] + tm[5] * cm[3])

    PdfReader(BytesIO(pdf)).pages[0].extract_text(visitor_text=visit)
    return found[0]


def _layout_pdf(table_height, rows=3, foot_h=20):
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, Table

    from apps.core import print_layout

    body = getSampleStyleSheet()["Normal"]

    def table(size, align):
        return [Table([["No.", "Item"]] + [[str(n), f"Row {n}"] for n in range(1, rows + 1)])]

    def foot(size, align):
        return [Paragraph(f"SIGN HERE {n}", body) for n in range(1, 6)]

    layout = {
        "blocks": [
            {"key": "lines", "x": 0, "y": 30, "w": 182, "h": 150},
            {"key": "foot", "x": 0, "y": 200, "w": 182, "h": foot_h},
        ],
        "table_height": table_height,
    }
    return print_layout.render(
        layout, {"lines": table, "foot": foot}, table="lines", compress=False
    )


def test_a_fixed_height_table_keeps_what_is_below_it_where_it_was_put():
    from reportlab.lib.units import mm

    from apps.core.print_layout import MARGIN_MM

    put = (297 - MARGIN_MM - 200) * mm  # the top of the foot block, from the page's bottom
    fixed = _y_of(_layout_pdf("fixed"), "SIGN HERE 1")
    fit = _y_of(_layout_pdf("fit"), "SIGN HERE 1")
    assert put - 15 < fixed < put  # its first line, just under the top of its box
    assert fit > fixed + 100 * mm  # moved up to follow the short table
    # A table longer than its box pushes what is below it down, as before.
    from io import BytesIO

    from pypdf import PdfReader

    pages = PdfReader(BytesIO(_layout_pdf("fixed", rows=60))).pages
    assert len(pages) == 2
    assert "SIGN HERE 1" not in pages[0].extract_text()
    assert "SIGN HERE 1" in pages[1].extract_text()


def test_a_box_too_small_for_what_it_holds_grows_instead_of_leaving_it_off():
    pdf = _layout_pdf("fixed", foot_h=5)  # five lines need about 22 mm
    for n in range(1, 6):
        assert f"SIGN HERE {n}".encode() in pdf


def test_the_designer_gets_what_each_block_prints_and_how_tall_it_needs_to_be(admin, order, stores):
    client = as_user(admin)
    assert client.post(f"{URL}contents/", {"layout": standard()}, format="json").json() == {
        "sample": None,
        "blocks": {},
    }
    note = deliveries.issue(stores, deliveries.create(stores, order, lines=lines(order, "60")))
    answer = client.post(f"{URL}contents/", {"layout": with_text("Thanks")}, format="json")
    assert answer.status_code == 200, answer.json()
    found = answer.json()
    assert found["sample"] == f"Delivery note {note.number}"
    blocks = found["blocks"]
    assert set(blocks) == {k for k, _, _ in delivery_layout.BLOCKS} | {"text-1"}
    assert blocks["text-1"]["items"][0]["text"] == "Thanks"
    table = blocks["lines"]["items"][0]
    assert table["t"] == "table" and len(table["cols"]) == len(table["rows"][0])
    texts = [p["text"] for row in table["rows"] for c in row for p in c["items"] if p["t"] == "p"]
    assert "Description" in texts and "60" in texts
    assert any(c["b"] != [0, 0, 0, 0] for row in table["rows"] for c in row)  # ruled lines
    assert 0 < blocks["title"]["needed"] < 15
    # Only those who change layouts see it (it shows a real document).
    refused = as_user(stores).post(f"{URL}contents/", {"layout": standard()}, format="json")
    assert refused.status_code in (400, 403)


def test_every_document_prints_through_its_layout_and_the_standard_holds_its_parts(
    admin, order, stores
):
    """No separate standard print any more: the designer shows what prints. Each standard box
    of the delivery note is big enough for what a usual note puts in it."""
    note = deliveries.issue(stores, deliveries.create(stores, order, lines=lines(order, "60")))
    assert print_templates.current(DOC) is None
    assert print_templates.layout_for(DOC) == standard()
    found = print_templates.contents(admin, DOC, standard())["blocks"]
    for b in standard()["blocks"]:
        if b["key"] != "lines":
            assert found[b["key"]]["needed"] <= b["h"], b["key"]
    assert b"DELIVERY NOTE" in delivery_printing.render(note, compress=False)
