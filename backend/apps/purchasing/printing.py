"""The printed purchase order (backlog P16-05), in the layout of SML's own purchase order
(sample PO26061701, received 31 Oct 2026):

letterhead with PURCHASE ORDER; "To:" the supplier's name and address; P.O. No., Date, Pay
Mode and Pay Terms on the left, Delivery Date and Deliver to on the right; the boxed lines
(Item, Description, UOM, Qty, Rate, Amount); the instructions to the supplier; Subtotal, the
taxes and the Grand Total in a box, in that order (testing T24, 21 Nov 2026: the Grand Total
came first, in the lines box, and a PO without tax had no tax line); "Yours Faithfully", the
company, and the signature lines for the Managing Director and Checked By. A PO not
approved is marked DRAFT – NOT APPROVED; a cancelled or revised one says so across every page.

VAT is left off the printed and emailed PO unless the Purchasing Officer unticks "Leave VAT off
this PO" (owner, 5 Dec 2026; Accountant's answer A2): its lines keep their tax codes, so the
Director still approves, and the invoice is still matched against, the full amount.
"""

from collections import OrderedDict
from decimal import Decimal

from apps.accounting import taxes
from apps.accounting.models import TaxCodeLine
from apps.core.models import Company

from .models import PurchaseOrder

St = PurchaseOrder.Status
MARKS = {
    St.DRAFT: "DRAFT – NOT APPROVED",
    St.AWAITING_APPROVAL: "DRAFT – NOT APPROVED",
    St.CANCELLED: "CANCELLED",
    St.REVISED: "REPLACED BY A REVISION",
}
INSTRUCTIONS = (
    "Please indicate our P.O. No in all your invoices, proforma invoices and other relevant "
    "documents, deliver to the above mentioned destination and invoice to the correct party.",
    "Payment will be made strictly up to the quantity and the relevant value of the purchase "
    "order.",
)


def _taxes(order: PurchaseOrder, *, printed: bool = False) -> OrderedDict:
    """Each tax component and rate with its amount, worked out line by line as when saved.
    `printed`: what the supplier sees, without the VAT when it is left off the PO."""
    found = OrderedDict()
    for line in order.lines.select_related("tax_code"):
        if line.tax_code is None:
            continue
        bases = {
            row.component_id: row.base for row in TaxCodeLine.objects.filter(tax_code=line.tax_code)
        }
        for part in taxes.calculate(line.tax_code, line.amount, order.po_date).lines:
            if printed and order.leave_vat_off and part.component.code == "VAT":
                continue
            key = (part.component.label, part.rate, bases.get(part.component.pk))
            found[key] = found.get(key, Decimal("0")) + part.amount
    return found


def vat_left_off(order: PurchaseOrder) -> bool:
    """Whether the PO has VAT that is not printed."""
    return order.leave_vat_off and sum(_taxes(order).values(), Decimal("0")) != sum(
        _taxes(order, printed=True).values(), Decimal("0")
    )


def printed_total(order: PurchaseOrder) -> Decimal:
    """The Grand Total the supplier sees: without the VAT when it is left off."""
    return order.subtotal + sum(_taxes(order, printed=True).values(), Decimal("0"))


def grand_total_label(order: PurchaseOrder) -> str:
    return "Grand Total\n(excluding VAT)" if vat_left_off(order) else "Grand Total"


def render(order: PurchaseOrder, *, compress: bool = True) -> bytes:
    """The printed PO:
    in the layout of the template designer (its standard layout until one is saved)."""
    from apps.core import print_templates

    return render_with_layout(
        order, print_templates.layout_for("purchase_order"), compress=compress
    )


def render_with_layout(order: PurchaseOrder, layout: dict, *, compress: bool = True) -> bytes:
    """The PO printed from a layout of the template designer (TD-07)."""
    from apps.core import print_layout

    from . import order_layout

    company = Company.objects.filter(pk=1).first()
    widths = {b["key"]: b["w"] for b in layout["blocks"]}
    return print_layout.render(
        layout,
        order_layout.contents(order, widths),
        table="lines",
        mark=MARKS.get(order.status, ""),
        title=f"Purchase order {order.label}",
        author=company.name if company else "",
        compress=compress,
    )
