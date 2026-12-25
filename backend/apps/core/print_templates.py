"""Saved layouts of printed documents (owner, 13 Nov 2026: the template designer).

The Admin and the Director ("edit_print_templates") move, size, hide and add blocks; each
save is a new version, so the history shows who changed what and when, and any version can
be brought back (as a new version). "Reset" saves the standard layout as a new version. The
newest version is printed; with none, the document prints in its standard layout.

A document joins the designer by adding itself to `_documents()`: its blocks (key, label,
may it be hidden), its standard layout, the key of its items table, and how to print one of
its documents with a layout.
"""

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from io import BytesIO

from django.core.files.base import ContentFile
from django.db import transaction

from . import print_layout
from .access import effective_access
from .audit import audit_context
from .models import PrintDesign, PrintImage, PrintTemplate, User
from .print_layout import ALIGN, PAGE_H_MM, PAGE_W_MM

MAX_TEXT_BLOCKS = 10
MAX_SHAPES = 30  # lines, boxes and pictures
SHAPE_NAMES = {"line": "A line", "box": "A box", "pic": "A picture"}
TABLE_HEIGHTS = ("fit", "fixed")  # the items table shrinks to its items, or keeps its box
MAX_DESIGNS = 20  # named templates per document, archived ones not counted
# The tax invoice and credit note (Gazette 2481/22, spec 6.1): what the law asks for stays easy
# to read in every template. TAX INVOICE stays prominent.
TAX_MIN_SIZES = {"title": 12, "*": 7}
MIN_CONTRAST = 4.5  # text against the white paper (the WCAG level for normal text)


class TemplateError(Exception):
    pass


@dataclass
class DocumentKind:
    label: str
    blocks: list  # (key, label, may be hidden)
    standard: dict
    table: str
    sample: object  # () -> a document to preview with, or None
    print_with: object  # (document, layout) -> PDF bytes
    # The company details its letterhead shows unless the template ticks others.
    details: frozenset = frozenset({"address", "phone", "email", "vat_no"})
    # Tax documents (spec 6.1): the smallest text size of the boxes the law asks for, by box
    # ("*" for any required box).
    min_sizes: dict | None = None


def _documents() -> dict[str, DocumentKind]:
    from apps.purchasing import order_layout, return_layout, return_printing
    from apps.purchasing import printing as po_printing
    from apps.purchasing.models import PurchaseOrder, SupplierReturn
    from apps.sales import (
        credit_note_layout,
        credit_note_printing,
        delivery_layout,
        delivery_printing,
        document_layout,
        invoice_layout,
        invoice_printing,
        printing,
        proforma_printing,
    )
    from apps.sales.models import CreditNote, DeliveryNote, ProformaInvoice, Quotation, TaxInvoice
    from apps.vouchers import printing as voucher_printing
    from apps.vouchers import voucher_layout
    from apps.vouchers.models import Voucher

    return {
        PrintTemplate.Document.DELIVERY_NOTE: DocumentKind(
            label="Delivery note",
            blocks=delivery_layout.BLOCKS,
            standard=delivery_layout.STANDARD,
            table="lines",
            sample=lambda: (
                DeliveryNote.objects.exclude(number="").order_by("-pk").first()
                or DeliveryNote.objects.order_by("-pk").first()
            ),
            print_with=delivery_printing.render_with_layout,
        ),
        PrintTemplate.Document.TAX_INVOICE: DocumentKind(
            label="Tax invoice",
            blocks=invoice_layout.BLOCKS,
            standard=invoice_layout.STANDARD,
            table="lines",
            sample=lambda: (
                TaxInvoice.objects.exclude(number="").order_by("-pk").first()
                or TaxInvoice.objects.order_by("-pk").first()
            ),
            print_with=invoice_printing.render_with_layout,
            details=frozenset({"email"}),
            min_sizes=TAX_MIN_SIZES,
        ),
        PrintTemplate.Document.CREDIT_NOTE: DocumentKind(
            label="Credit note",
            blocks=credit_note_layout.BLOCKS,
            standard=credit_note_layout.STANDARD,
            table="lines",
            sample=lambda: (
                CreditNote.objects.exclude(number="").order_by("-pk").first()
                or CreditNote.objects.order_by("-pk").first()
            ),
            print_with=credit_note_printing.render_with_layout,
            min_sizes=TAX_MIN_SIZES,
        ),
        PrintTemplate.Document.QUOTATION: DocumentKind(
            label="Quotation",
            blocks=document_layout.BLOCKS,
            standard=document_layout.STANDARD,
            table="lines",
            sample=lambda: (
                Quotation.objects.exclude(number="").order_by("-pk").first()
                or Quotation.objects.order_by("-pk").first()
            ),
            print_with=printing.render_with_layout,
        ),
        PrintTemplate.Document.PROFORMA: DocumentKind(
            label="Proforma invoice",
            blocks=document_layout.BLOCKS,
            standard=document_layout.PROFORMA_STANDARD,
            table="lines",
            sample=lambda: (
                ProformaInvoice.objects.exclude(number="").order_by("-pk").first()
                or ProformaInvoice.objects.order_by("-pk").first()
            ),
            print_with=proforma_printing.render_with_layout,
        ),
        PrintTemplate.Document.PURCHASE_ORDER: DocumentKind(
            label="Purchase order",
            blocks=order_layout.BLOCKS,
            standard=order_layout.STANDARD,
            table="lines",
            sample=lambda: (
                PurchaseOrder.objects.exclude(number="").order_by("-pk").first()
                or PurchaseOrder.objects.order_by("-pk").first()
            ),
            print_with=po_printing.render_with_layout,
        ),
        PrintTemplate.Document.SUPPLIER_RETURN: DocumentKind(
            label="Goods return note",
            blocks=return_layout.BLOCKS,
            standard=return_layout.STANDARD,
            table="lines",
            sample=lambda: SupplierReturn.objects.order_by("-pk").first(),
            print_with=return_printing.render_with_layout,
        ),
        PrintTemplate.Document.VOUCHER: DocumentKind(
            label="Payment voucher",
            blocks=voucher_layout.BLOCKS,
            standard=voucher_layout.STANDARD,
            table="lines",
            sample=lambda: Voucher.objects.exclude(number="").order_by("-pk").first(),
            print_with=voucher_printing.render_with_layout,
            details=frozenset(
                {"address", "phone", "email", "website", "vat_no", "registration_no"}
            ),
        ),
    }


def kind(document: str) -> DocumentKind:
    found = _documents().get(document)
    if found is None:
        raise TemplateError("There is no layout for that document.")
    return found


def can_edit(user: User) -> bool:
    return effective_access(user).can("edit_print_templates")


def _refuse_unless_editor(user: User) -> None:
    if not can_edit(user):
        raise TemplateError("Only the Admin and the Director change the layout of documents.")


# The template chosen by the person printing (owner, 25 Dec 2026: "print with" a named
# template); set by the print views around one print, read by layout_for.
_chosen: ContextVar[int | None] = ContextVar("print_design_chosen", default=None)


@contextmanager
def choosing(design_id):
    """Print with this named template instead of the document's default. A template that is
    unknown, archived or of another document is ignored: the default prints."""
    try:
        value = int(design_id) if design_id not in (None, "") else None
    except (TypeError, ValueError):
        value = None
    token = _chosen.set(value)
    try:
        yield
    finally:
        _chosen.reset(token)


def default_design(document: str) -> PrintDesign:
    """The document's default template, made ("Main") the first time it is needed."""
    found = PrintDesign.objects.filter(document=document, is_default=True).first()
    if found is not None:
        return found
    kind(document)
    with transaction.atomic():
        found, _ = PrintDesign.objects.get_or_create(
            document=document, is_default=True, defaults={"name": "Main"}
        )
    return found


def design(document: str, design_id=None) -> PrintDesign:
    """A template of this document (archived ones included), or its default."""
    if design_id in (None, ""):
        return default_design(document)
    try:
        found = PrintDesign.objects.filter(document=document, pk=int(design_id)).first()
    except (TypeError, ValueError):
        found = None
    if found is None:
        raise TemplateError("That template does not exist.")
    return found


def current(document: str, chosen: PrintDesign | None = None) -> PrintTemplate | None:
    target = chosen or default_design(document)
    return PrintTemplate.objects.filter(design=target).order_by("-version").first()


def layout_for(document: str) -> dict:
    """The layout to print with: the template chosen for this print if there is one,
    otherwise the document's default template; a template never saved prints the standard
    layout. Every print goes through the layout, so the designer shows what prints (owner,
    25 Dec 2026)."""
    chosen = None
    wanted = _chosen.get()
    if wanted is not None:
        chosen = PrintDesign.objects.filter(pk=wanted, document=document, archived=False).first()
    found = current(document, chosen)
    return found.layout if found else kind(document).standard


def _number(value, name: str, low: float, high: float) -> float:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise TemplateError(f"{name} must be a number.") from None
    if not number.is_finite() or number < Decimal(str(low)) or number > Decimal(str(high)):
        raise TemplateError(f"{name} must be from {low} to {high}.")
    return float(round(number, 1))


def clean(document: str, layout) -> dict:
    """Check a layout from the designer and keep only what it may hold."""
    spec = kind(document)
    if not isinstance(layout, dict) or not isinstance(layout.get("blocks"), list):
        raise TemplateError("The layout has no blocks.")
    labels = {key: (label, may_hide) for key, label, may_hide in spec.blocks}
    seen, out, texts, shapes = set(), [], 0, 0
    for raw in layout["blocks"]:
        if not isinstance(raw, dict):
            raise TemplateError("A block is not readable.")
        key = str(raw.get("key", ""))
        own = key.startswith("text-")
        if not own and key not in labels and not print_layout.is_shape(key):
            raise TemplateError(f"Unknown block {key!r}.")
        if key in seen:
            raise TemplateError(f"The block {key!r} is there twice.")
        seen.add(key)
        if print_layout.is_shape(key):
            shapes += 1
            out.append(_shape(raw, key))
            continue
        name = "Your text" if own else labels[key][0]
        block = {
            "key": key,
            "x": _number(raw.get("x"), f"{name}: left", 0, PAGE_W_MM - 5),
            "y": _number(raw.get("y"), f"{name}: top", 0, PAGE_H_MM - 5),
            "w": _number(raw.get("w"), f"{name}: width", 5, PAGE_W_MM),
            "h": _number(raw.get("h"), f"{name}: height", 4, PAGE_H_MM),
            "size": _number(raw.get("size", 9), f"{name}: text size", 6, 24),
            "align": raw.get("align") if raw.get("align") in ALIGN else "left",
        }
        if block["x"] + block["w"] > PAGE_W_MM + 0.05 or block["y"] + block["h"] > PAGE_H_MM + 0.05:
            raise TemplateError(f"{name} goes past the edge of the page.")
        required = not own and not labels[key][1]
        if raw.get("hidden"):
            if required:
                raise TemplateError(f"{name} must stay on the document.")
            block["hidden"] = True
        _look(raw, block, name)
        if required and spec.min_sizes:
            smallest = spec.min_sizes.get(key, spec.min_sizes.get("*", 6))
            if block["size"] < smallest:
                raise TemplateError(
                    f"{name}: the law asks for it on every {spec.label.lower()}, so its text "
                    f"size must be at least {smallest}."
                )
        if own:
            texts += 1
            text = str(raw.get("text", "")).strip()
            if not text:
                raise TemplateError("A text block is empty: type its text or remove it.")
            block["text"] = text[:500]
        out.append(block)
    missing = [labels[k][0] for k in labels if k not in seen]
    if missing:
        raise TemplateError(f"The layout must have every block: {', '.join(missing)} missing.")
    if texts > MAX_TEXT_BLOCKS:
        raise TemplateError(f"At most {MAX_TEXT_BLOCKS} text blocks.")
    if shapes > MAX_SHAPES:
        raise TemplateError(f"At most {MAX_SHAPES} lines, boxes and pictures.")
    if spec.min_sizes:
        _nothing_covers_the_law(spec, out, labels)
    cleaned = {"blocks": out}
    if layout.get("table_height") in TABLE_HEIGHTS:
        cleaned["table_height"] = layout["table_height"]
    details = layout.get("details")
    if details:
        if not isinstance(details, dict) or any(k not in print_layout.DETAILS for k in details):
            raise TemplateError("Unknown company detail.")
        cleaned["details"] = {k: bool(v) for k, v in details.items()}
    logo = layout.get("logo")
    if logo not in (None, "", "company"):
        if logo == "none":
            cleaned["logo"] = "none"
        else:
            try:
                picture = PrintImage.objects.filter(pk=int(logo)).first()
            except (TypeError, ValueError):
                picture = None
            if picture is None:
                raise TemplateError("That logo picture does not exist.")
            cleaned["logo"] = picture.pk
    return cleaned


def _colour(raw, name: str) -> str:
    colour = str(raw).lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", colour):
        raise TemplateError(f"{name}: the colour must be like #1f3a93.")
    return colour


def _shape(raw: dict, key: str) -> dict:
    """A line, a box or a picture placed on the page (owner, 25 Dec 2026)."""
    kind = key.split("-", 1)[0]
    name = SHAPE_NAMES[kind]
    shape = {
        "key": key,
        "x": _number(raw.get("x"), f"{name}: left", 0, PAGE_W_MM - 1),
        "y": _number(raw.get("y"), f"{name}: top", 0, PAGE_H_MM - 1),
        "w": _number(raw.get("w"), f"{name}: width", 1, PAGE_W_MM),
        "h": _number(raw.get("h"), f"{name}: height", 1 if kind != "pic" else 4, PAGE_H_MM),
    }
    if shape["x"] + shape["w"] > PAGE_W_MM + 0.05 or shape["y"] + shape["h"] > PAGE_H_MM + 0.05:
        raise TemplateError(f"{name} goes past the edge of the page.")
    if kind in ("line", "box"):
        shape["weight"] = _number(raw.get("weight", 0.75), f"{name}: thickness", 0, 4)
        if kind == "line" and not shape["weight"]:
            raise TemplateError("A line needs a thickness.")
        if raw.get("colour") not in (None, "", "#000000"):
            shape["colour"] = _colour(raw["colour"], name)
    if kind == "box" and raw.get("fill"):
        fill = _colour(raw["fill"], name)
        if _contrast(fill) > 1.6:
            raise TemplateError(
                "A box's fill must be a light colour, so text on it stays readable."
            )
        shape["fill"] = fill
    if kind == "pic":
        try:
            picture = PrintImage.objects.filter(pk=int(raw.get("image"))).first()
        except (TypeError, ValueError):
            picture = None
        if picture is None:
            raise TemplateError("A picture on the page must be one of the uploaded pictures.")
        shape["image"] = picture.pk
    return shape


def _nothing_covers_the_law(spec: DocumentKind, blocks: list, labels: dict) -> None:
    """On a tax document no picture or filled box may lie over a box the law asks for."""

    def overlap(a, b):
        return (
            a["x"] < b["x"] + b["w"]
            and b["x"] < a["x"] + a["w"]
            and a["y"] < b["y"] + b["h"]
            and b["y"] < a["y"] + a["h"]
        )

    required = [b for b in blocks if b["key"] in labels and not labels[b["key"]][1]]
    for shape in blocks:
        if not (shape["key"].startswith("pic-") or shape.get("fill")):
            continue
        for box in required:
            if overlap(shape, box):
                raise TemplateError(
                    f"{SHAPE_NAMES[shape['key'].split('-', 1)[0]]} lies over "
                    f"{labels[box['key']][0]}, which the law asks for on every "
                    f"{spec.label.lower()}: move it clear."
                )


def _contrast(colour: str) -> float:
    """How well a colour reads on white paper: 1 (white) to 21 (black)."""

    def channel(hex2: str) -> float:
        c = int(hex2, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(colour[i : i + 2]) for i in (1, 3, 5))
    return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05)


def _look(raw: dict, block: dict, name: str) -> None:
    """The block's font, bold and colour (owner, 25 Dec 2026)."""
    font = raw.get("font")
    if font not in (None, "", "helvetica"):
        if font not in print_layout.FONTS:
            raise TemplateError(f"{name}: unknown font.")
        block["font"] = font
    if raw.get("bold"):
        block["bold"] = True
    colour = raw.get("colour")
    if colour not in (None, "", "#000000"):
        colour = _colour(colour, name)
        if _contrast(colour) < MIN_CONTRAST:
            raise TemplateError(f"{name}: that colour is too light to read on white paper.")
        block["colour"] = colour


def save(user: User, document: str, layout, note: str = "", design_id=None) -> PrintTemplate:
    _refuse_unless_editor(user)
    cleaned = clean(document, layout)
    target = design(document, design_id)
    if target.archived:
        raise TemplateError("Bring this template back before changing it.")
    return _new_version(user, target, cleaned, note)


def _new_version(user: User, target: PrintDesign, layout: dict, note: str) -> PrintTemplate:
    with transaction.atomic(), audit_context("print_template_saved", note):
        last = (
            PrintTemplate.objects.select_for_update().filter(design=target).order_by("-version")
        ).first()
        return PrintTemplate.objects.create(
            document=target.document,
            design=target,
            version=(last.version + 1) if last else 1,
            layout=layout,
            note=str(note or "").strip()[:200],
            created_by=user,
        )


def reset(user: User, document: str, design_id=None) -> PrintTemplate:
    return save(user, document, kind(document).standard, "Back to the standard layout", design_id)


def restore(user: User, document: str, version, design_id=None) -> PrintTemplate:
    target = design(document, design_id)
    old = PrintTemplate.objects.filter(design=target, version=version).first()
    if old is None:
        raise TemplateError("That version does not exist.")
    return save(user, document, old.layout, f"Version {old.version} brought back", design_id)


def _name(document: str, name, exclude: int | None = None) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise TemplateError("Give the template a name.")
    if len(name) > 60:
        raise TemplateError("A template name is at most 60 characters.")
    taken = PrintDesign.objects.filter(document=document, archived=False, name__iexact=name)
    if exclude is not None:
        taken = taken.exclude(pk=exclude)
    if taken.exists():
        raise TemplateError(f"There is already a template called {name!r}.")
    return name


def copy(user: User, document: str, name, from_id=None) -> PrintDesign:
    """A new template starting as a copy of another (its newest version), or of the default."""
    _refuse_unless_editor(user)
    source = design(document, from_id)
    if PrintDesign.objects.filter(document=document, archived=False).count() >= MAX_DESIGNS:
        raise TemplateError(f"At most {MAX_DESIGNS} templates for one document.")
    with transaction.atomic(), audit_context("print_design_copied", source.name):
        new = PrintDesign.objects.create(
            document=document, name=_name(document, name), created_by=user
        )
        latest = current(document, source)
        if latest is not None:
            _new_version(user, new, latest.layout, f"Copied from {source.name}")
    return new


def rename(user: User, document: str, design_id, name) -> PrintDesign:
    _refuse_unless_editor(user)
    target = design(document, design_id)
    with transaction.atomic(), audit_context("print_design_renamed"):
        target.name = _name(document, name, exclude=target.pk)
        target.save(update_fields=["name"])
    return target


def make_default(user: User, document: str, design_id) -> PrintDesign:
    _refuse_unless_editor(user)
    target = design(document, design_id)
    if target.archived:
        raise TemplateError("Bring this template back before making it the default.")
    with transaction.atomic(), audit_context("print_design_default"):
        PrintDesign.objects.select_for_update().filter(document=document, is_default=True).exclude(
            pk=target.pk
        ).update(is_default=False)
        target.is_default = True
        target.save(update_fields=["is_default"])
    return target


def archive(user: User, document: str, design_id) -> PrintDesign:
    """ "Delete" a template: it is no longer offered for printing, but its history is kept and
    it can be brought back."""
    _refuse_unless_editor(user)
    target = design(document, design_id)
    if target.is_default:
        raise TemplateError("Make another template the default before deleting this one.")
    with transaction.atomic(), audit_context("print_design_archived"):
        target.archived = True
        target.save(update_fields=["archived"])
    return target


def bring_back(user: User, document: str, design_id) -> PrintDesign:
    _refuse_unless_editor(user)
    target = design(document, design_id)
    with transaction.atomic(), audit_context("print_design_brought_back"):
        target.name = _name(document, target.name, exclude=target.pk)
        target.archived = False
        target.save(update_fields=["archived", "name"])
    return target


def preview(user: User, document: str, layout) -> bytes:
    """The latest document printed with an unsaved layout, to check it before saving."""
    _refuse_unless_editor(user)
    spec = kind(document)
    sample = spec.sample()
    if sample is None:
        raise TemplateError(
            f"Make a {spec.label.lower()} first: the preview prints the latest one."
        )
    return spec.print_with(sample, clean(document, layout))


def contents(user: User, document: str, layout) -> dict:
    """What each block of the layout prints for the latest real document, described for the
    designer page (so it shows the document as it will print), with the height each block
    needs. Only for those who may change layouts: it shows a real document."""
    _refuse_unless_editor(user)
    spec = kind(document)
    cleaned = clean(document, layout)
    sample = spec.sample()
    if sample is None:
        return {"sample": None, "blocks": {}}
    with print_layout.capturing() as found:
        spec.print_with(sample, cleaned)
    name = getattr(sample, "number", "") or getattr(sample, "label", "") or f"#{sample.pk}"
    return {"sample": f"{spec.label} {name}", "blocks": found}


def _designs(document: str) -> list[dict]:
    default_design(document)
    out = []
    for d in PrintDesign.objects.filter(document=document).order_by(
        "archived", "-is_default", "name"
    ):
        latest = current(document, d)
        out.append(
            {
                "id": d.pk,
                "name": d.name,
                "is_default": d.is_default,
                "archived": d.archived,
                "version": latest.version if latest else None,
            }
        )
    return out


def page(user: User, document: str, design_id=None) -> dict:
    spec = kind(document)
    target = design(document, design_id)
    found = current(document, target)
    history = PrintTemplate.objects.filter(design=target).select_related("created_by")
    return {
        "document": document,
        "label": spec.label,
        "design": {
            "id": target.pk,
            "name": target.name,
            "is_default": target.is_default,
            "archived": target.archived,
        },
        "designs": _designs(document),
        "page": {"width": PAGE_W_MM, "height": PAGE_H_MM},
        "blocks": [{"key": k, "label": label, "may_hide": h} for k, label, h in spec.blocks],
        "fonts": list(print_layout.FONTS),
        "details": [
            {"key": k, "label": label, "standard": k in spec.details}
            for k, label in print_layout.DETAILS.items()
        ],
        "min_sizes": spec.min_sizes or {},
        "images": images(),
        "table": spec.table,
        "standard": spec.standard,
        "layout": found.layout if found else spec.standard,
        "version": found.version if found else None,
        "history": [
            {
                "version": t.version,
                "note": t.note,
                "by": t.created_by.full_name,
                "at": t.created_at,
            }
            for t in history.order_by("-version")[:50]
        ],
        "can_edit": can_edit(user),
    }


def choices(document: str) -> list[dict]:
    """The templates a person printing may pick from, the default first."""
    kind(document)
    default_design(document)
    return [
        {"id": d.pk, "name": d.name, "is_default": d.is_default}
        for d in PrintDesign.objects.filter(document=document, archived=False).order_by(
            "-is_default", "name"
        )
    ]


def documents() -> list[dict]:
    out = []
    for key, spec in _documents().items():
        found = current(key)
        out.append(
            {
                "document": key,
                "label": spec.label,
                "version": found.version if found else None,
                "templates": PrintDesign.objects.filter(document=key, archived=False).count(),
            }
        )
    return out


# --- Pictures for templates (owner, 25 Dec 2026) -----------------------------------------
IMAGE_MAX_BYTES = 2 * 1024 * 1024
IMAGE_MAX_SIDE = 5000


def images() -> list[dict]:
    return [
        {"id": i.pk, "name": i.name, "width": i.width, "height": i.height}
        for i in PrintImage.objects.filter(archived=False)
    ]


def upload_image(user: User, uploaded, name: str = "") -> PrintImage:
    """A PNG or JPEG picture for templates: a logo or a picture on the page."""
    from PIL import Image as Picture

    from .organisation import OrganisationError, image_extension

    _refuse_unless_editor(user)
    if uploaded is None:
        raise TemplateError("Choose a picture to upload.")
    if uploaded.size > IMAGE_MAX_BYTES:
        raise TemplateError("The picture must be 2 MB or smaller.")
    content = uploaded.read()
    try:
        extension = image_extension(content, "The picture")
    except OrganisationError as error:
        raise TemplateError(str(error)) from None
    try:
        with Picture.open(BytesIO(content)) as picture:
            picture.verify()
        with Picture.open(BytesIO(content)) as picture:
            width, height = picture.size
    except Exception:  # noqa: BLE001 - any unreadable picture is refused the same way
        raise TemplateError("The picture cannot be read.") from None
    if max(width, height) > IMAGE_MAX_SIDE:
        raise TemplateError(f"The picture must be at most {IMAGE_MAX_SIDE} pixels wide and high.")
    name = " ".join(str(name or getattr(uploaded, "name", "") or "Picture").split())[:60]
    with transaction.atomic(), audit_context("print_image_uploaded"):
        image = PrintImage(name=name, width=width, height=height, created_by=user)
        image.file.save(f"picture.{extension}", ContentFile(content), save=False)
        image.save()
    return image


def archive_image(user: User, pk) -> PrintImage:
    """Take a picture off the list; templates that use it keep printing it."""
    _refuse_unless_editor(user)
    image = PrintImage.objects.filter(pk=pk).first()
    if image is None:
        raise TemplateError("That picture does not exist.")
    with transaction.atomic(), audit_context("print_image_archived"):
        image.archived = True
        image.save(update_fields=["archived"])
    return image
