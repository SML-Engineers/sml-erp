"""TD-05: the quotation in the template designer. The customer, the title, Our Ref and date,
the lines with taxes and total, and the terms stay on it; the letterhead, notes, closing
lines and slogan may be hidden; the quotation prints from the saved layout with its marks;
the other documents' layouts are not touched."""

# ruff: noqa: F811  (fixtures shared with test_quotation_pdf)
import copy

import pytest

from apps.core import print_templates
from apps.core.models import PrintTemplate
from apps.core.print_templates import TemplateError
from apps.sales import document_layout, printing

from .test_access import as_user, person
from .test_quotation_pdf import (  # noqa: F401
    accountant,
    aluflex,
    approved,
    director,
    draft,
    executive,
    memory_storage,
    text,
    vat_sscl,
)

pytestmark = pytest.mark.django_db

DOC = "quotation"
URL = f"/api/v1/print-templates/{DOC}/"
REQUIRED = ["customer", "title", "refs", "lines", "terms"]
OPTIONAL = ["letterhead", "notes", "closing", "slogan"]


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


def standard():
    return copy.deepcopy(document_layout.STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


def test_the_standard_layout_has_every_block_and_fits_the_page():
    assert print_templates.clean(DOC, standard()) == standard()
    assert {b["key"] for b in standard()["blocks"]} == {k for k, _, _ in document_layout.BLOCKS}
    assert {k for k, _, may_hide in document_layout.BLOCKS if not may_hide} == set(REQUIRED)


@pytest.mark.parametrize("key", REQUIRED)
def test_a_required_part_cannot_be_hidden(admin, key):
    layout = standard()
    block(layout, key)["hidden"] = True
    with pytest.raises(TemplateError, match="must stay on the document"):
        print_templates.save(admin, DOC, layout)
    assert not PrintTemplate.objects.exists()


def test_the_quotation_prints_from_the_saved_layout(admin, approved):
    layout = standard()
    for key in ("closing", "slogan"):
        block(layout, key)["hidden"] = True
    layout["blocks"].append(
        {"key": "text-1", "x": 0, "y": 250, "w": 182, "h": 8, "size": 9, "text": "Thank you"}
    )
    print_templates.save(admin, DOC, layout)
    pdf = text(approved)
    for expected in (
        b"QUOTATION",
        f"Our Ref: {approved.number}".encode(),
        b"Aluflex Lanka (Pvt) Ltd",
        b"11,800.00",
        b"295.00",  # SSCL 2.5%
        b"12,095.00",  # subtotal
        b"VAT (18%)",
        b"2,177.10",
        b"14,272.10",
        b"Drawing AL-221",
        b"For 5 pcs: LKR 11,000.00 each",
        b"EXW",
        b"14 Days",
        b"Thank you",
    ):
        assert expected in pdf, expected
    for gone in (b"Managing Director", b"EXCELLENCE THROUGH EXPERTISE", b"NOT APPROVED"):
        assert gone not in pdf, gone
    assert print_templates.current("tax_invoice") is None


def test_a_draft_from_a_layout_keeps_its_mark(admin, draft):
    print_templates.save(admin, DOC, standard())
    assert b"NOT APPROVED" in text(draft)


def test_the_preview_prints_the_latest_quotation_only_for_the_admin_and_director(
    admin, draft, executive
):
    client = as_user(admin)
    answer = client.post(f"{URL}preview/", {"layout": standard()}, format="json")
    assert answer["Content-Type"] == "application/pdf"
    assert not PrintTemplate.objects.exists()  # nothing saved
    assert as_user(executive).post(
        f"{URL}preview/", {"layout": standard()}, format="json"
    ).status_code in (400, 403)


def test_no_quotation_yet_says_so(admin):
    assert as_user(admin).post(f"{URL}preview/", {"layout": standard()}, format="json").json() == {
        "detail": "Make a quotation first: the preview prints the latest one."
    }


def test_without_a_saved_layout_the_quotation_prints_the_standard_layout(approved, monkeypatch):
    """Every print goes through the designer's layout, so the designer shows what prints
    (owner, 25 Dec 2026)."""
    used = []
    real = printing.render_with_layout
    monkeypatch.setattr(
        printing,
        "render_with_layout",
        lambda q, layout, **k: used.append(layout) or real(q, layout, **k),
    )
    pdf = text(approved)
    assert used == [standard()]
    assert b"Managing Director" in pdf and b"EXCELLENCE THROUGH EXPERTISE" in pdf
