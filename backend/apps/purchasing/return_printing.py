"""The printed goods return note (backlog P16-12/P16-13): sent with the goods to the
supplier, signed by the stores person and by whoever takes the goods. A draft or a return
still waiting for the Director prints marked NOT YET APPROVED."""




from .models import SupplierReturn


def mark_for(ret: SupplierReturn) -> str:
    return "" if ret.status == SupplierReturn.Status.CONFIRMED else "NOT YET APPROVED"


def render(ret: SupplierReturn, *, compress: bool = True) -> bytes:
    """The printed note:
    in the layout of the template designer (its standard layout until one is saved)."""
    from apps.core import print_templates

    return render_with_layout(ret, print_templates.layout_for("supplier_return"), compress=compress)


def render_with_layout(ret: SupplierReturn, layout: dict, *, compress: bool = True) -> bytes:
    """The note printed from a layout of the template designer (TD-08)."""
    from apps.core import print_layout

    from . import return_layout

    widths = {b["key"]: b["w"] for b in layout["blocks"]}
    return print_layout.render(
        layout,
        return_layout.contents(ret, widths),
        table="lines",
        mark=mark_for(ret),
        title=f"Goods return note {ret.number}",
        compress=compress,
    )
