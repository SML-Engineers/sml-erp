"""Delivery notes (backlog P2-04, spec 5.3 and 6).

- Made against an open (or partly delivered) sales order by Sales or the stores: the
  quantity of each order line that leaves now, the vehicle, driver and delivery address.
- Numbered DN{YY}{MM}{DD}{XX} on creation, in the saving transaction (rule 10).
- The stores issue it (Stores: Enter), not Sales (retest round 6). Issuing checks that no
  line delivers more than is still to deliver (also a database rule), moves the order to
  Partly delivered or Delivered, and makes it printable for the customer to sign. The
  signed copy, who received the goods and when are recorded when it comes back.
- An issued note never changes (database guard). A mistake is corrected by cancelling it with
  a reason: its quantities are open on the order again. A note on a tax invoice cannot be
  cancelled (P2-05; also a database rule once the invoice is issued).
- Finished-goods stock (P3-16): a line may take a finished part out of stock (by default
  the part of the line's job or production order), at its stock value, charged to cost of
  sales when the note is issued and brought back if it is cancelled (`inventory.finished`).
"""

import hashlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_FLOOR, Decimal

from django.db import transaction
from django.db.models import Q, QuerySet, Sum
from django.utils import timezone

from apps.core.access import division_scope, effective_access
from apps.core.audit import audit_context
from apps.core.models import User
from apps.core.numbering import NumberSeriesError, allocate
from apps.inventory import finished
from apps.inventory.stock import StockError

from .models import (
    DeliveryNote,
    DeliveryNoteLine,
    DeliveryNoteSetPart,
    QuotationLine,
    SalesOrder,
    SalesOrderLine,
)
from .services import SalesError, _decimal

DOC = "delivery_note"
QTY = Decimal("0.001")
St = DeliveryNote.Status
OS = SalesOrder.Status
DELIVERABLE = (OS.OPEN, OS.PARTLY_DELIVERED)
COUNTED = (St.ISSUED, St.RECEIVED)
MAX_FILE_BYTES = 20 * 1024 * 1024
FILE_TYPES = {
    b"%PDF": ("application/pdf", ".pdf"),
    b"\xff\xd8\xff": ("image/jpeg", ".jpg"),
    b"\x89PNG\r\n\x1a\n": ("image/png", ".png"),
}


DEFAULT = object()  # the part of the line's job or production order


@dataclass
class PartInput:
    """Pieces of one part of a set on the note (owner, 25 Dec 2026)."""

    part: QuotationLine
    quantity: object
    item: object = DEFAULT


@dataclass
class LineInput:
    order_line: SalesOrderLine
    quantity: object
    item: object = DEFAULT  # an Item, None for no part, or DEFAULT
    # For a set: the pieces of each of its parts. Left empty with a quantity of sets, every
    # part goes in full for that many sets.
    parts: list[PartInput] = field(default_factory=list)


# --- Who may do what ---------------------------------------------------------------------


def can_view(user: User) -> bool:
    access = effective_access(user)
    return access.has("sales", "view") or access.has("stores", "view")


def can_enter(user: User) -> bool:
    access = effective_access(user)
    return access.has("sales", "enter") or access.has("stores", "enter")


def can_manage(user: User) -> bool:
    """Cancels issued notes: the Sales Manager or the store supervisor."""
    access = effective_access(user)
    return access.has("sales", "approve") or access.has("stores", "enter")


def _sees_all(user: User) -> bool:
    """A Sales Executive (Sales: Enter, without Approve, and no stores access) sees the notes
    of their own orders; everyone else sees all of their divisions'."""
    access = effective_access(user)
    if access.has("stores", "view") or access.has("sales", "approve"):
        return True
    return not access.has("sales", "enter")


def visible(user: User) -> QuerySet[DeliveryNote]:
    if not can_view(user):
        return DeliveryNote.objects.none()
    rows = DeliveryNote.objects.filter(order__division__in=division_scope(user))
    return rows if _sees_all(user) else rows.filter(order__created_by=user)


def deleted_drafts(user: User) -> list[dict]:
    """Deleted draft delivery notes the user would have seen, so every number is accounted
    for (owner, 7 Dec 2026). A note's division and customer are its order's."""
    from apps.core import deleted_drafts as drafts

    if not can_view(user):
        return []
    orders = SalesOrder.objects.filter(division__in=division_scope(user))
    if not _sees_all(user):
        orders = orders.filter(created_by=user)
    found = {o.number: o for o in orders.select_related("division", "customer")}
    return drafts.deleted(
        user,
        DeliveryNote,
        date_field="delivery_date",
        division=lambda values: (
            found[values["order"]].division.code if values.get("order") in found else None
        ),
        keep=lambda values: values.get("order") in found,
        party=lambda values: found[values["order"]].customer.name,
    )


def orders_to_deliver(user: User) -> QuerySet[SalesOrder]:
    """The orders this user may make a delivery note for."""
    if not can_enter(user):
        return SalesOrder.objects.none()
    rows = SalesOrder.objects.filter(
        status__in=DELIVERABLE, division__in=division_scope(user)
    ).select_related("customer", "division")
    return rows if _sees_all(user) else rows.filter(created_by=user)


def can_edit(user: User, note: DeliveryNote) -> bool:
    return note.status == St.DRAFT and note.created_by_id == user.pk and can_enter(user)


def can_issue(user: User, note: DeliveryNote) -> bool:
    """Stores send the goods out (retest round 6, owner's decision 16 Dec 2026): Sales makes
    the draft, and a person with Stores: Enter issues it, so the one who sells is not the
    one who confirms the goods left."""
    return note.status == St.DRAFT and effective_access(user).has("stores", "enter")


def can_receive(user: User, note: DeliveryNote) -> bool:
    return note.status == St.ISSUED and can_enter(user)


def _invoiced(note: DeliveryNote) -> bool:
    return DeliveryNoteLine.objects.filter(note=note, invoice_line__isnull=False).exists()


def can_cancel(user: User, note: DeliveryNote) -> bool:
    return note.status in COUNTED and can_manage(user) and not _invoiced(note)


# --- Quantities ------------------------------------------------------------------------------


def delivered(order: SalesOrder, *, besides: DeliveryNote | None = None) -> dict[int, Decimal]:
    """Quantity delivered so far per order line (issued and signed notes)."""
    lines = DeliveryNoteLine.objects.filter(note__order=order, note__status__in=COUNTED)
    if besides is not None:
        lines = lines.exclude(note=besides)
    return {
        row["order_line"]: row["total"]
        for row in lines.values("order_line").annotate(total=Sum("quantity"))
    }


def set_parts(line: SalesOrderLine) -> list[QuotationLine]:
    """The parts of the set an order line is for; [] for a line that is not a set."""
    source = line.quotation_line
    if source is None or not source.is_set:
        return []
    return list(source.set_parts.order_by("line_no"))


def pieces_delivered(
    order: SalesOrder, *, besides: DeliveryNote | None = None
) -> dict[tuple[int, int], Decimal]:
    """Pieces of each part of each set delivered so far, by (order line, part)."""
    rows = DeliveryNoteSetPart.objects.filter(
        line__note__order=order, line__note__status__in=COUNTED
    )
    if besides is not None:
        rows = rows.exclude(line__note=besides)
    return {
        (r["line__order_line"], r["part"]): r["total"]
        for r in rows.values("line__order_line", "part").annotate(total=Sum("quantity"))
    }


def complete_sets(line: SalesOrderLine, parts, pieces: dict[int, Decimal]) -> Decimal:
    """Whole sets made up by the pieces delivered of each part (by part id): all of them once
    every part is in full, else the whole sets every part has reached."""
    if all(pieces.get(p.pk, 0) >= line.quantity * p.qty_per_set for p in parts):
        return line.quantity
    whole = min(
        (Decimal(pieces.get(p.pk, 0)) / p.qty_per_set).to_integral_value(ROUND_FLOOR) for p in parts
    )
    return min(whole, line.quantity)


def set_progress(order: SalesOrder, *, besides: DeliveryNote | None = None) -> dict:
    """For each set line of the order: each part's pieces ordered, delivered and still to
    deliver (the order shows which parts are still to come)."""
    done = pieces_delivered(order, besides=besides)
    out = {}
    for line in order.lines.select_related("quotation_line"):
        parts = set_parts(line)
        if not parts:
            continue
        out[line.pk] = [
            {
                "part": p,
                "ordered": line.quantity * p.qty_per_set,
                "delivered": done.get((line.pk, p.pk), Decimal("0")),
                "left": line.quantity * p.qty_per_set - done.get((line.pk, p.pk), Decimal("0")),
            }
            for p in parts
        ]
    return out


def sets_invoiceable(line: SalesOrderLine, *, besides: DeliveryNote | None = None) -> Decimal:
    """Sets of a set line not yet taken up by the notes (issued or signed) for invoicing."""
    rows = DeliveryNoteLine.objects.filter(order_line=line, note__status__in=COUNTED)
    if besides is not None:
        rows = rows.exclude(note=besides)
    taken = rows.aggregate(total=Sum("invoice_quantity"))["total"] or Decimal("0")
    return max(line.quantity - taken, Decimal("0"))


def can_invoice_whole_set(user: User, row: DeliveryNoteLine) -> bool:
    from . import invoices

    return (
        row.note.status in COUNTED
        and row.set_parts.exists()
        and not hasattr_invoice(row)
        and sets_invoiceable(row.order_line) > 0
        and invoices.can_prepare(user)
    )


def hasattr_invoice(row: DeliveryNoteLine) -> bool:
    return DeliveryNoteLine.objects.filter(pk=row.pk, invoice_line__isnull=False).exists()


def invoice_whole_set(user: User, note: DeliveryNote, row_id: int, reason: str) -> DeliveryNote:
    """The customer agreed to be invoiced for the full set before its last parts are delivered
    (owner, 25 Dec 2026): this note's set line takes every set not yet invoiced, so the next
    invoice charges them; the parts still to come stay on the order and are delivered as
    usual (their stock and cost leave only then), and are never invoiced again."""
    from . import invoices

    reason = (reason or "").strip()
    if not reason:
        raise SalesError("Say what the customer agreed, e.g. Full invoice agreed by phone.")
    if not invoices.can_prepare(user):
        raise SalesError("Only Sales or the Accountant prepare tax invoices.")
    with audit_context("set_invoiced_in_full", reason), transaction.atomic():
        note = DeliveryNote.objects.select_for_update().get(pk=note.pk)
        row = note.lines.select_related("order_line").filter(pk=row_id).first()
        if row is None or not row.set_parts.exists():
            raise SalesError("Choose a set line of this delivery note.")
        if note.status not in COUNTED:
            raise SalesError("Issue the delivery note first.")
        if hasattr_invoice(row):
            raise SalesError("This line is already on a tax invoice.")
        SalesOrderLine.objects.select_for_update().filter(pk=row.order_line_id).first()
        left = sets_invoiceable(row.order_line)
        if left <= 0:
            raise SalesError(f"Line {row.order_line.line_no}: every set is already invoiced.")
        row.invoice_quantity += left
        row.whole_set_by = user
        row.whole_set_at = timezone.now()
        row.whole_set_reason = reason[:300]
        row.save(
            update_fields=["invoice_quantity", "whole_set_by", "whole_set_at", "whole_set_reason"]
        )
        return note


def set_text(row: DeliveryNoteLine) -> str:
    """For the printed note: what a set holds and the pieces of each part on this note."""
    from .services import set_contents

    source = row.order_line.quotation_line
    if source is None or not source.is_set:
        return ""
    text = "\n" + set_contents(source)
    here = list(row.set_parts.select_related("part"))
    if here:
        text += "\nOn this note: " + "; ".join(
            f"{x.quantity.normalize():f} {x.part.unit} {x.part.description.splitlines()[0]}"
            for x in here
        )
    return text


def remaining(order: SalesOrder) -> dict[int, Decimal]:
    done = delivered(order)
    return {line.pk: line.quantity - done.get(line.pk, Decimal("0")) for line in order.lines.all()}


def _order_status(order: SalesOrder) -> str:
    done = delivered(order)
    if not done:
        return OS.OPEN
    if all(done.get(line.pk, 0) >= line.quantity for line in order.lines.all()):
        return OS.DELIVERED
    return OS.PARTLY_DELIVERED


def _move_order(order: SalesOrder) -> None:
    """Open, Partly delivered or Delivered, from what the issued notes deliver. An order
    completed or cancelled by hand stays so."""
    if order.status in (OS.COMPLETED, OS.CANCELLED):
        return
    status = _order_status(order)
    if status != order.status:
        with audit_context("sales_order_delivery_status"):
            order.status = status
            order.save(update_fields=["status"])


# --- Making and changing -----------------------------------------------------------------------


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _header(note: DeliveryNote, values: dict) -> None:
    if "delivery_date" in values:
        when = values["delivery_date"]
        if not isinstance(when, date):
            raise SalesError("The delivery date is not a date.")
        if when > timezone.localdate() + timedelta(days=30):
            raise SalesError("The delivery date is more than 30 days ahead.")
        note.delivery_date = when
    if "vehicle_no" in values:
        note.vehicle_no = _text(values["vehicle_no"], 30).upper()
    if "driver" in values:
        note.driver = _text(values["driver"], 100)
    if "delivery_address" in values:
        note.delivery_address = str(values["delivery_address"] or "").strip()[:1000]
    if "notes" in values:
        note.notes = str(values["notes"] or "").strip()[:2000]


def _require_part(order_line, item) -> None:
    """Retest round 9: a line made on a production order or job leaves from stock. Leaving
    "Part from stock" empty would let the goods go out without being made or taken out of the
    finished goods store, and be invoiced with no cost of sales."""
    made = finished.part_for(order_line)
    if item is None and made is not None:
        raise SalesError(
            f"Line {order_line.line_no}: {made.code} is made for this line on a production order "
            f"or job, so it must leave from stock: give {made.code} as the part from stock."
        )


def _set_rows(note: DeliveryNote, line: SalesOrderLine, g: LineInput, parts) -> tuple:
    """The pieces of each part of a set on the note, checked; and the whole sets they make
    up with what other notes delivered (only whole sets are invoiced)."""
    where = f"Line {line.line_no}"
    given = list(g.parts)
    if not given:
        if g.quantity in (None, ""):
            raise SalesError(f"{where} is a set: give the pieces of each part delivered.")
        sets = _decimal(g.quantity, f"quantity on line {line.line_no}", QTY, positive=True)
        given = [PartInput(p, sets * p.qty_per_set) for p in parts]
    by_id = {p.pk: p for p in parts}
    before = pieces_delivered(note.order, besides=note)
    rows, seen = [], set()
    for x in given:
        part = by_id.get(getattr(x.part, "pk", None))
        if part is None:
            raise SalesError(f"{where}: a part is not in this set.")
        if part.pk in seen:
            raise SalesError(f"{where}: {part.description} appears twice.")
        seen.add(part.pk)
        what = f"{where}, {part.description}"
        quantity = _decimal(x.quantity, f"quantity of {part.description}", QTY, positive=False)
        if quantity == 0:
            continue
        left = line.quantity * part.qty_per_set - before.get((line.pk, part.pk), Decimal("0"))
        if quantity > left:
            raise SalesError(
                f"{what}: only {max(left, Decimal('0')).normalize():f} {part.unit} is still to "
                "deliver."
            )
        item = finished.part_for(line, part) if x.item is DEFAULT else x.item
        made = finished.part_for(line, part)
        if item is None and made is not None:
            raise SalesError(
                f"{what}: {made.code} is made for it on a job, so it must leave from stock: "
                f"give {made.code} as the part from stock."
            )
        if item is not None:
            try:
                finished.check_part(item, what)
            except StockError as error:
                raise SalesError(str(error)) from None
        rows.append((part, quantity, item))
    if not rows:
        raise SalesError(f"{where}: give the pieces of at least one part of the set.")
    had = {p.pk: before.get((line.pk, p.pk), Decimal("0")) for p in parts}
    now = dict(had)
    for part, quantity, _ in rows:
        now[part.pk] += quantity
    return rows, complete_sets(line, parts, now) - complete_sets(line, parts, had)


def _fill(note: DeliveryNote, given: list[LineInput], *, check_remaining: bool) -> None:
    if not given:
        raise SalesError("Enter the quantity delivered on at least one line.")
    order = note.order
    left = remaining(order) if check_remaining else {}
    seen = set()
    rows, set_rows = [], {}
    for g in given:
        line = g.order_line
        if line.order_id != order.pk:
            raise SalesError("A line is not on this sales order.")
        if line.pk in seen:
            raise SalesError(f"Line {line.line_no} appears twice.")
        seen.add(line.pk)
        parts = set_parts(line)
        if parts:
            # A set may go part by part (owner, 25 Dec 2026).
            pieces, sets = _set_rows(note, line, g, parts)
            set_rows[line.pk] = pieces
            billed = min(sets, sets_invoiceable(line, besides=note))
            rows.append(
                DeliveryNoteLine(
                    note=note, order_line=line, quantity=sets, item=None, invoice_quantity=billed
                )
            )
            continue
        quantity = _decimal(g.quantity, f"quantity on line {line.line_no}", QTY, positive=True)
        if check_remaining and quantity > left[line.pk]:
            raise SalesError(
                f"Line {line.line_no}: only {left[line.pk].normalize():f} {line.unit} is still "
                f"to deliver."
            )
        item = finished.part_for(line) if g.item is DEFAULT else g.item
        _require_part(line, item)
        if item is not None:
            try:
                finished.check_part(item, f"Line {line.line_no}")
            except StockError as error:
                raise SalesError(str(error)) from None
        rows.append(
            DeliveryNoteLine(
                note=note, order_line=line, quantity=quantity, item=item, invoice_quantity=quantity
            )
        )
    note.lines.all().delete()
    for row in DeliveryNoteLine.objects.bulk_create(rows):
        for part, quantity, item in set_rows.get(row.order_line_id, []):
            DeliveryNoteSetPart.objects.create(line=row, part=part, quantity=quantity, item=item)


def _recheck_sets(note: DeliveryNote) -> None:
    """On issue: the pieces of each set are checked again against what other notes issued
    since the draft, and the whole sets this note completes are worked out again."""
    before = pieces_delivered(note.order, besides=note)
    for row in note.lines.select_related("order_line__quotation_line"):
        here = list(row.set_parts.select_related("part"))
        if not here:
            continue
        line = row.order_line
        parts = set_parts(line)
        for x in here:
            left = line.quantity * x.part.qty_per_set - before.get((line.pk, x.part_id), 0)
            if x.quantity > left:
                raise SalesError(
                    f"Line {line.line_no}, {x.part.description}: only "
                    f"{max(left, Decimal('0')).normalize():f} {x.part.unit} is still to deliver. "
                    "Change the draft."
                )
        had = {p.pk: before.get((line.pk, p.pk), Decimal("0")) for p in parts}
        now = dict(had)
        for x in here:
            now[x.part_id] += x.quantity
        sets = complete_sets(line, parts, now) - complete_sets(line, parts, had)
        # A set already invoiced in full (customer agreed) is not invoiced again.
        billed = min(sets, sets_invoiceable(line, besides=note))
        if (sets, billed) != (row.quantity, row.invoice_quantity):
            row.quantity = sets
            row.invoice_quantity = billed
            row.save(update_fields=["quantity", "invoice_quantity"])


def create(user: User, order: SalesOrder, *, lines: list[LineInput], **values) -> DeliveryNote:
    if not can_enter(user):
        raise SalesError("Only Sales or the stores make delivery notes.")
    with audit_context("delivery_note_created"), transaction.atomic():
        order = SalesOrder.objects.select_for_update().get(pk=order.pk)
        if not orders_to_deliver(user).filter(pk=order.pk).exists():
            raise SalesError("Delivery notes are made only for open sales orders you may see.")
        today = timezone.localdate()
        note = DeliveryNote(
            order=order,
            delivery_date=today,
            delivery_address=order.delivery_address,
            created_by=user,
        )
        _header(note, values)
        try:
            note.number = allocate(DOC, division=order.division, on_date=today)
        except NumberSeriesError as error:
            raise SalesError(str(error)) from None
        note.save()
        _fill(note, lines, check_remaining=True)
        return note


def save(user: User, note: DeliveryNote, *, lines: list[LineInput], **values) -> DeliveryNote:
    with audit_context("delivery_note_changed"), transaction.atomic():
        note = DeliveryNote.objects.select_for_update().get(pk=note.pk)
        if not can_edit(user, note):
            raise SalesError("Only the person who made a draft delivery note changes it.")
        _header(note, values)
        note.updated_at = timezone.now()
        note.save()
        _fill(note, lines, check_remaining=True)
        return note


def delete(user: User, note: DeliveryNote) -> None:
    with audit_context("delivery_note_deleted"), transaction.atomic():
        note = DeliveryNote.objects.select_for_update().get(pk=note.pk)
        if not can_edit(user, note):
            raise SalesError("Only the person who made a draft delivery note deletes it.")
        note.delete()


def value_lkr(lines) -> Decimal:
    """What delivery note lines are worth to the customer in LKR: each its share of the order
    line's total (after discount, with tax), at the order's exchange rate."""
    total = Decimal("0")
    for x in lines:
        ol = x.order_line
        if ol.quantity > 0:
            total += ol.total * x.quantity / ol.quantity * ol.order.exchange_rate
    return total.quantize(Decimal("0.01"))


def not_invoiced_lkr(customer, *, besides: DeliveryNote) -> Decimal:
    """Goods delivered to the customer that are not yet on an issued invoice."""
    lines = (
        DeliveryNoteLine.objects.filter(
            note__order__customer=customer, note__status__in=(St.ISSUED, St.RECEIVED)
        )
        .exclude(note=besides)
        .exclude(invoice_line__invoice__status="issued")
        .select_related("order_line__order")
    )
    return value_lkr(lines)


def issue(user: User, note: DeliveryNote) -> DeliveryNote:
    """The goods leave. A customer over its credit limit or with overdue invoices is stopped
    until the Director allows this delivery note (owner's retest, 15 Dec 2026)."""
    from . import receivables

    try:
        return _issue(user, note)
    except receivables.CreditBlocked as blocked:
        receivables.hold(user, blocked)
        raise SalesError(str(blocked)) from None


def _issue(user: User, note: DeliveryNote) -> DeliveryNote:
    """The goods leave: the order's quantities are checked again (another note may have been
    issued since the draft was made), and the order moves on."""
    from . import receivables

    with audit_context("delivery_note_issued"), transaction.atomic():
        note = DeliveryNote.objects.select_for_update().get(pk=note.pk)
        if not can_issue(user, note):
            raise SalesError(
                "The stores issue a delivery note when the goods leave: ask the stores person."
            )
        order = SalesOrder.objects.select_for_update().get(pk=note.order_id)
        if order.status not in DELIVERABLE:
            raise SalesError(f"Sales order {order.number} is {order.get_status_display().lower()}.")
        _recheck_sets(note)
        left = remaining(order)
        for line in note.lines.select_related("order_line"):
            if line.set_parts.exists():
                continue  # checked part by part above
            _require_part(line.order_line, line.item)
            if line.quantity > left[line.order_line_id]:
                ol = line.order_line
                raise SalesError(
                    f"Line {ol.line_no}: only {left[ol.pk].normalize():f} {ol.unit} is still to "
                    "deliver. Change the draft."
                )
        if not note.lines.exists():
            raise SalesError("The delivery note has no lines.")
        receivables.require(
            user,
            kind="delivery_note",
            document_id=note.pk,
            label=f"Delivery note {note.number}",
            customer=order.customer,
            amount_lkr=value_lkr(note.lines.select_related("order_line__order")),
            also_lkr=not_invoiced_lkr(order.customer, besides=note),
        )
        try:
            finished.deliver(user, note)  # P3-16: the parts leave stock, at cost of sales
        except StockError as error:
            raise SalesError(str(error)) from None
        note.status = St.ISSUED
        note.issued_by = user
        note.issued_at = timezone.now()
        note.updated_at = note.issued_at
        note.save(update_fields=["status", "issued_by", "issued_at", "updated_at", "cost_entry"])
        # P3-18: completed orders of lines now delivered in full are closed.
        from apps.production import closing

        closing.after_delivery(user, note)
        _move_order(order)
        if order.status == OS.DELIVERED:
            # A set invoiced in full before its last parts: nothing is left to invoice.
            from . import invoices

            invoices._complete_order(order.pk)
        return note


def record_receipt(
    user: User, note: DeliveryNote, *, received_by: str, received_on, signed_copy=None
) -> DeliveryNote:
    """The customer's signed copy has come back."""
    name = _text(received_by, 100)
    if not name:
        raise SalesError("Enter the name of the person who received the goods.")
    if not isinstance(received_on, date):
        raise SalesError("Enter the date the goods were received.")
    with audit_context("delivery_note_received"), transaction.atomic():
        note = DeliveryNote.objects.select_for_update().get(pk=note.pk)
        if not can_receive(user, note):
            raise SalesError("Only an issued delivery note is marked as signed by the customer.")
        if received_on < note.delivery_date or received_on > timezone.localdate():
            raise SalesError("The date received is between the delivery date and today.")
        note.received_by = name
        note.received_on = received_on
        if signed_copy is not None:
            _attach(note, signed_copy)
        note.status = St.RECEIVED
        note.updated_at = timezone.now()
        note.save()
        return note


def _attach(note: DeliveryNote, uploaded) -> None:
    if uploaded.size > MAX_FILE_BYTES:
        raise SalesError("The file is larger than 20 MB.")
    content = uploaded.read()
    kind = next((k for magic, k in FILE_TYPES.items() if content.startswith(magic)), None)
    if kind is None:
        raise SalesError("The signed copy must be a JPG, PNG or PDF file.")
    content_type, extension = kind
    digest = hashlib.sha256(content).hexdigest()
    uploaded.seek(0)
    note.signed_copy_name = (uploaded.name or f"signed{extension}").replace("/", "_")[-200:]
    note.signed_copy_type = content_type
    note.signed_copy_sha256 = digest
    note.signed_copy.save(f"{note.number}-signed{extension}", uploaded, save=False)


def cancel(user: User, note: DeliveryNote, reason: str) -> DeliveryNote:
    reason = (reason or "").strip()
    if not reason:
        raise SalesError("Give a reason for cancelling the delivery note.")
    with audit_context("delivery_note_cancelled", reason), transaction.atomic():
        note = DeliveryNote.objects.select_for_update().get(pk=note.pk)
        if note.status in COUNTED and _invoiced(note):
            raise SalesError(
                "The delivery note is on a tax invoice: delete the draft invoice, or correct an "
                "issued one with a credit note."
            )
        if not can_cancel(user, note):
            raise SalesError(
                "An issued delivery note is cancelled by the Sales Manager or the stores."
            )
        order = SalesOrder.objects.select_for_update().get(pk=note.order_id)
        if note.status in COUNTED:
            _no_later_set_notes(note)
            try:
                finished.undeliver(user, note, reason)
            except StockError as error:
                raise SalesError(str(error)) from None
        note.status = St.CANCELLED
        note.cancel_reason = reason[:1000]
        note.cancelled_by = user
        note.cancelled_at = timezone.now()
        note.updated_at = timezone.now()
        note.save(
            update_fields=["status", "cancel_reason", "updated_at", "cancelled_by", "cancelled_at"]
        )
        _move_order(order)
        return note


def _no_later_set_notes(note: DeliveryNote) -> None:
    """The sets a later note completed rest on this note's pieces: that note goes first."""
    lines = note.lines.filter(set_parts__isnull=False).values_list("order_line", flat=True)
    later = (
        DeliveryNote.objects.filter(
            order=note.order_id,
            status__in=COUNTED,
            lines__order_line__in=list(lines),
            lines__set_parts__isnull=False,
        )
        .filter(Q(issued_at__gt=note.issued_at) if note.issued_at else Q(pk__gt=note.pk))
        .exclude(pk=note.pk)
        .order_by("issued_at")
        .first()
    )
    if later is not None:
        raise SalesError(
            f"Delivery note {later.number} delivered more of the same set after this one: "
            "cancel it first."
        )


def has_open_notes(order: SalesOrder) -> bool:
    """Draft, issued or signed notes stop an order being cancelled."""
    return order.deliveries.filter(~Q(status=St.CANCELLED)).exists()


def invoiced_notes(note_ids) -> set[int]:
    """The notes whose lines are on an issued tax invoice, for clear statuses (owner, 16 Nov
    2026). An invoice takes every line of a note, and draft invoices do not count."""
    return set(
        DeliveryNoteLine.objects.filter(
            note_id__in=list(note_ids), invoice_line__invoice__status="issued"
        ).values_list("note_id", flat=True)
    )
