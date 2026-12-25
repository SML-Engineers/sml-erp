"""The printed delivery note (P2-04), in the letterhead of SML's sales documents: the
customer and delivery address, DELIVERY NOTE with our reference, the date, the order and the
customer's PO; each line with its description, drawing number, quantity ordered and
quantity delivered now (no prices); vehicle and driver; and a box for the customer to sign,
print their name, date and stamp. A draft or cancelled note carries a large mark."""



from apps.core.models import Company

from .models import DeliveryNote

MARKS = {
    DeliveryNote.Status.DRAFT: "DRAFT – NOT ISSUED",
    DeliveryNote.Status.CANCELLED: "CANCELLED",
}


def render(note: DeliveryNote, *, compress: bool = True) -> bytes:
    """The printed note:
    in the layout of the template designer (its standard layout until one is saved)."""
    from apps.core import print_templates

    return render_with_layout(note, print_templates.layout_for("delivery_note"), compress=compress)


def render_with_layout(note: DeliveryNote, layout: dict, *, compress: bool = True) -> bytes:
    """The note printed from a layout of the template designer (owner, 13 Nov 2026)."""
    from apps.core import print_layout

    from . import delivery_layout

    widths = {b["key"]: b["w"] for b in layout["blocks"]}
    company = Company.objects.filter(pk=1).first()
    return print_layout.render(
        layout,
        delivery_layout.contents(note, widths),
        table="lines",
        mark=MARKS.get(note.status, ""),
        title=f"Delivery note {note.number}",
        author=company.name if company else "",
        compress=compress,
    )
