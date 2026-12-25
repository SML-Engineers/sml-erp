"""Fonts, bold, colours, the logo and ticks for single company details in print templates
(owner, 25 Dec 2026, from QuickBooks' Basic Customisation). The tax invoice's required boxes
stay readable in every template."""

# ruff: noqa: F811  (fixtures shared with test_delivery_notes)
import copy
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image as Picture

from apps.core import print_layout, print_templates
from apps.core.models import Company, PrintImage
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


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


@pytest.fixture
def note(order, stores):
    Company.objects.filter(pk=1).update(
        phone="011 225 3327", email="sml@sltnet.lk", website="www.sml.lk", tin="114486400"
    )
    return deliveries.issue(stores, deliveries.create(stores, order, lines=lines(order, "60")))


def standard():
    return copy.deepcopy(delivery_layout.STANDARD)


def block(layout, key):
    return next(b for b in layout["blocks"] if b["key"] == key)


def png(size=(40, 20), colour=(200, 0, 0)):
    out = BytesIO()
    Picture.new("RGB", size, colour).save(out, format="PNG")
    return out.getvalue()


def printed(note, layout, admin):
    print_templates.save(admin, DOC, layout)
    return delivery_printing.render(note, compress=False)


def test_a_part_prints_in_another_font_in_bold_and_in_a_colour(admin, note):
    layout = standard()
    block(layout, "customer").update(font="times", bold=True, colour="#1F3A93")
    saved = print_templates.save(admin, DOC, layout)
    assert block(saved.layout, "customer") == block(layout, "customer") | {"colour": "#1f3a93"}
    pdf = delivery_printing.render(note, compress=False)
    assert b"/Times-Bold" in pdf
    assert b".121569 .227451 .576471 rg" in pdf  # the colour, as the PDF writes it
    # The designer is told which font each part prints in.
    found = print_templates.contents(admin, DOC, layout)["blocks"]
    assert {p["font"] for p in found["customer"]["items"] if p["t"] == "p"} == {"times"}
    assert all(p["bold"] for p in found["customer"]["items"] if p["t"] == "p")


@pytest.mark.parametrize(
    "change,message",
    [
        ({"font": "comic"}, "unknown font"),
        ({"colour": "#eeeeee"}, "too light to read"),
        ({"colour": "red"}, "must be like #1f3a93"),
    ],
)
def test_a_look_that_cannot_print_well_is_refused(admin, change, message):
    layout = standard()
    block(layout, "customer").update(change)
    with pytest.raises(TemplateError, match=message):
        print_templates.save(admin, DOC, layout)


def test_the_tax_invoices_required_boxes_stay_readable(admin):
    def saving(key, size):
        layout = copy.deepcopy(invoice_layout.STANDARD)
        block(layout, key)["size"] = size
        return print_templates.save(admin, "tax_invoice", layout)

    with pytest.raises(TemplateError, match="TAX INVOICE.*text size must be at least 12"):
        saving("title", 11)
    with pytest.raises(TemplateError, match="text size must be at least 7"):
        saving("parties", 6)
    saving("title", 12)
    saving("letterhead", 6)  # not asked for by the law
    with pytest.raises(TemplateError, match="too light"):
        layout = copy.deepcopy(invoice_layout.STANDARD)
        block(layout, "words")["colour"] = "#bbbbbb"
        print_templates.save(admin, "tax_invoice", layout)


def test_single_company_details_are_ticked_on_or_off_in_the_letterhead(admin, note):
    pdf = printed(note, standard(), admin)
    assert b"Tel: 011 225 3327" in pdf and b"Web:" not in pdf and b"TIN:" not in pdf
    layout = standard() | {"details": {"phone": False, "website": True, "tin": True}}
    pdf = printed(note, layout, admin)
    assert b"Tel:" not in pdf and b"Web: www.sml.lk" in pdf and b"TIN: 114486400" in pdf
    with pytest.raises(TemplateError, match="Unknown company detail"):
        print_templates.save(admin, DOC, standard() | {"details": {"fax": True}})
    page = print_templates.page(admin, DOC)
    assert {d["key"]: d["standard"] for d in page["details"]}["phone"] is True
    assert {d["key"]: d["standard"] for d in page["details"]}["website"] is False


def test_the_logo_is_left_off_or_another_picture_is_used(admin, note, memory_storage):
    Company.objects.get(pk=1).logo.save("logo.png", SimpleUploadedFile("l.png", png()))
    assert b"/Subtype /Image" in printed(note, standard(), admin)
    assert b"/Subtype /Image" not in printed(note, standard() | {"logo": "none"}, admin)
    other = print_templates.upload_image(
        admin, SimpleUploadedFile("iso.png", png((60, 30), (0, 90, 0))), "ISO mark"
    )
    assert (other.width, other.height, other.name) == (60, 30, "ISO mark")
    pdf = printed(note, standard() | {"logo": other.pk}, admin)
    assert b"/Width 60" in pdf and b"/Height 30" in pdf
    with pytest.raises(TemplateError, match="does not exist"):
        print_templates.save(admin, DOC, standard() | {"logo": 99999})
    # Archived, it is off the list, but a template that uses it keeps printing it.
    print_templates.archive_image(admin, other.pk)
    assert print_templates.images() == []
    assert b"/Width 60" in delivery_printing.render(note, compress=False)


def test_pictures_are_checked_and_only_the_admin_and_director_upload(admin, stores, memory_storage):
    with pytest.raises(TemplateError, match="PNG or JPEG"):
        print_templates.upload_image(admin, SimpleUploadedFile("x.png", b"GIF89a....."))
    with pytest.raises(TemplateError, match="cannot be read"):
        print_templates.upload_image(admin, SimpleUploadedFile("x.png", b"\x89PNG\r\n\x1a\nbroken"))
    big = SimpleUploadedFile("big.png", b"\x89PNG" + b"0" * (2 * 1024 * 1024 + 1))
    with pytest.raises(TemplateError, match="2 MB or smaller"):
        print_templates.upload_image(admin, big)
    with pytest.raises(TemplateError, match="Only the Admin and the Director"):
        print_templates.upload_image(stores, SimpleUploadedFile("a.png", png()))
    answer = as_user(admin).post(
        "/api/v1/print-images/", {"file": SimpleUploadedFile("a.png", png()), "name": "Stamp"}
    )
    assert answer.status_code == 201, answer.json()
    assert [i["name"] for i in answer.json()["images"]] == ["Stamp"]
    picture = PrintImage.objects.get()
    shown = as_user(admin).get(f"/api/v1/print-images/{picture.pk}/")
    assert shown.status_code == 200 and shown["Content-Type"] == "image/png"
    assert as_user(stores).get(f"/api/v1/print-images/{picture.pk}/").status_code in (200, 403)


def test_restyle_keeps_bold_parts_bold():
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph

    heavy = Paragraph("TAX INVOICE", ParagraphStyle("t", fontName="Helvetica-Bold"))
    (out,) = print_layout.restyle([heavy], "times", False, None)
    assert out.style.fontName == "Times-Bold"
