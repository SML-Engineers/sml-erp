"""Finished parts leaving stock on delivery (backlog P3-16 part 2; the owner's default of
3 Nov 2026: "no finished-goods stock until Phase 3").

- A delivery note line takes a finished part out of the order division's main store: by
  default the part of the line's job order or production order, or one chosen on the draft;
  none for tooling, services or parts not held in stock.
- When the note is issued, each such line leaves stock, lots oldest first, at the part's
  weighted average stock value (which since P3-16 holds its full production cost), and
  the value is charged to cost of sales: Dr Cost of finished goods sold, Cr the part's
  inventory account, in the order's division. Not enough in stock: the note is refused, as
  production must be approved (and so in stock) before it is delivered.
- Cancelling an issued note brings the parts back into the same lots at the same value and
  reverses the journal.
"""

from decimal import ROUND_HALF_UP, Decimal

from apps.accounting import journal
from apps.accounting.services import AccountingError

from . import issues
from .models import Item, StockMovement, Store
from .stock import StockError

ZERO = Decimal("0")
K = StockMovement.Kind


def part_for(order_line, part=None) -> Item | None:
    """The finished part of a sales order line: of its production orders, else its jobs. For
    a part of a set (`part`, a quotation line), the part of its jobs."""
    from apps.production.models import JobOrder, ProductionOrder

    if part is not None:
        job = (
            JobOrder.objects.filter(sales_line=order_line, set_part=part, item__isnull=False)
            .exclude(status=JobOrder.Status.CANCELLED)
            .select_related("item")
            .first()
        )
        return job.item if job else None
    order = (
        ProductionOrder.objects.filter(sales_line=order_line)
        .exclude(status=ProductionOrder.Status.CANCELLED)
        .select_related("item")
        .first()
    )
    if order is not None:
        return order.item
    job = (
        JobOrder.objects.filter(sales_line=order_line, item__isnull=False)
        .exclude(status=JobOrder.Status.CANCELLED)
        .select_related("item")
        .first()
    )
    return job.item if job else None


def check_part(item: Item, where: str) -> Item:
    if item.category != Item.Category.FINISHED or not item.is_stock or not item.is_active:
        raise StockError(f"{where}: {item.code} is not an active finished part held in stock.")
    return item


def deliver(user, note) -> None:
    """Take the note's parts out of stock and charge their value to cost of sales."""
    order = note.order
    store = Store.objects.filter(
        division=order.division, kind=Store.Kind.MAIN, is_active=True
    ).first()
    # What leaves: each line's part, or for a set (owner, 25 Dec 2026) each of its parts.
    lines = []
    for x in note.lines.select_related("item", "order_line"):
        rows = list(x.set_parts.select_related("item", "part"))
        if rows:
            lines += [
                (r, f"Line {x.order_line.line_no}, {r.part.description}") for r in rows if r.item_id
            ]
        elif x.item_id:
            lines.append((x, f"Line {x.order_line.line_no}"))
    if not lines:
        return
    if store is None:
        raise StockError(f"Division {order.division.code} has no main store for finished parts.")
    Store.objects.select_for_update().filter(pk=store.pk).first()
    plan, taken = [], {}
    for x, where in lines:
        item = check_part(x.item, where)
        left, value_of_line = x.quantity, ZERO
        for lot, on_hand in issues.lots(item, store):
            used = sum((q for i, lot_, q, _ in plan if i.pk == item.pk and lot_ == lot), ZERO)
            free = on_hand - used
            if left <= 0 or free <= 0:
                continue
            part = min(free, left)
            so_far = taken.get(item.pk, (ZERO, ZERO))
            value = issues.take_value(item, part, so_far)
            plan.append((item, lot, part, value))
            taken[item.pk] = (so_far[0] + part, so_far[1] + value)
            value_of_line += value
            left -= part
        if left > 0:
            # Owner's testing (W15, 12 Nov 2026): plain figures, the quantity asked for, and
            # wording that fits a workshop job (completed) as well as a moulding report (approved).
            raise StockError(
                f"{where}: only {(x.quantity - left).normalize():,f} {item.unit} of {item.code} "
                f"are in {store.code}, not {x.quantity.normalize():,f}. Finish or approve more "
                "production first."
            )
        x.cost = value_of_line
        x.save(update_fields=["cost"])
    for x in note.lines.all():
        parts = list(x.set_parts.all())
        if parts:
            x.cost = sum((r.cost for r in parts), ZERO)
            x.save(update_fields=["cost"])
    total = sum((v for *_, v in plan), ZERO)
    entry = None
    if total:
        by_item: dict[int, list] = {}
        for item, _, _, value in plan:
            by_item.setdefault(item.pk, [item, ZERO])[1] += value
        rows = [
            journal.Line(
                account=issues.system_account("finished_goods_sold", "Cost of finished goods sold"),
                debit=total,
                division=order.division,
                description=f"{note.number} {order.customer.name}",
            )
        ]
        for item, value in by_item.values():
            rows.append(
                journal.Line(
                    account=issues.inventory_account(item),
                    credit=value,
                    division=order.division,
                    description=f"{note.number} {item.code} {item.name}",
                )
            )
        try:
            entry = journal.post(
                user,
                entry_date=note.delivery_date,
                narration=f"Finished parts delivered: {note.number}, {order.number}",
                lines=rows,
                source_type="delivery_note",
                source_id=note.number,
            )
        except AccountingError as error:
            raise StockError(str(error)) from None
    for item, lot, part, value in plan:
        StockMovement.objects.create(
            item=item,
            store=store,
            division=store.division,
            lot_no=lot,
            kind=K.DELIVERED,
            movement_date=note.delivery_date,
            quantity=-part,
            value=-value,
            journal_entry=entry,
            created_by=user,
        )
    note.cost_entry = entry


def undeliver(user, note, reason: str) -> None:
    """A cancelled note: its parts come back into the same lots at the same value."""
    if note.cost_entry_id is None:
        return
    taken = (
        StockMovement.objects.filter(kind=K.DELIVERED, journal_entry=note.cost_entry)
        if note.cost_entry_id
        else StockMovement.objects.none()
    )
    reversal = None
    if note.cost_entry_id:
        try:
            reversal = journal.reverse(
                user, note.cost_entry, reason=f"Delivery note cancelled: {reason}"
            )
        except AccountingError as error:
            raise StockError(str(error)) from None
    for m in taken:
        StockMovement.objects.create(
            item=m.item,
            store=m.store,
            division=m.division,
            lot_no=m.lot_no,
            kind=K.UNDELIVERED,
            movement_date=note.delivery_date,
            quantity=-m.quantity,
            value=-m.value,
            journal_entry=reversal,
            created_by=user,
        )


def take_back(user, credit_note) -> None:
    """Goods returned on an approved credit note come back into the main store of the order's
    division, at the cost they left at, and that cost comes off cost of sales (owner's
    retest, 15 Dec 2026). Lines without a part from stock move nothing."""
    if credit_note.kind != "return":
        return
    lines = [
        x
        for x in credit_note.lines.select_related(
            "invoice_line__delivery_line__item", "invoice_line__delivery_line__note"
        )
        if x.quantity > 0
    ]
    division = credit_note.division
    plan = []  # (item, lot, quantity, value)
    for x in lines:
        delivered = x.invoice_line.delivery_line
        if delivered is None:  # a catch-up invoice: nothing left the ERP's stock
            continue
        # A set (owner, 25 Dec 2026): each part comes back, as many pieces as the sets
        # returned hold, at the cost its pieces left at.
        pieces = [
            (r.item, x.quantity * r.part.qty_per_set, r.quantity, r.cost)
            for r in delivered.set_parts.select_related("item", "part")
            if r.item_id
        ]
        if not pieces and delivered.item_id:
            pieces = [(delivered.item, x.quantity, delivered.quantity, delivered.cost)]
        for item, quantity, left, cost in pieces:
            value = ZERO
            if cost and left:
                value = (cost * min(quantity, left) / left).quantize(Decimal("0.01"), ROUND_HALF_UP)
            out = (
                StockMovement.objects.filter(
                    kind=K.DELIVERED, item=item, journal_entry=delivered.note.cost_entry
                )
                .order_by("-id")
                .first()
                if delivered.note.cost_entry_id
                else None
            )
            lot = out.lot_no if out else f"RET-{credit_note.number}"[:40]
            plan.append((item, lot, quantity, value))
    if not plan:
        return
    store = Store.objects.filter(division=division, kind=Store.Kind.MAIN, is_active=True).first()
    if store is None:
        raise StockError(f"Division {division.code} has no main store for finished parts.")
    total = sum((v for *_, v in plan), ZERO)
    entry = None
    if total:
        rows = [
            journal.Line(
                account=issues.system_account("finished_goods_sold", "Cost of finished goods sold"),
                credit=total,
                division=division,
                description=f"{credit_note.number} {credit_note.customer.name}",
            )
        ]
        for item, _, _, value in plan:
            if value:
                rows.append(
                    journal.Line(
                        account=issues.inventory_account(item),
                        debit=value,
                        division=division,
                        description=f"{credit_note.number} {item.code} {item.name}",
                    )
                )
        try:
            entry = journal.post(
                user,
                entry_date=credit_note.credit_date,
                narration=f"Goods returned by the customer: credit note {credit_note.number}",
                lines=rows,
                source_type="credit_note_return",
                source_id=credit_note.number,
            )
        except AccountingError as error:
            raise StockError(str(error)) from None
    for item, lot, quantity, value in plan:
        StockMovement.objects.create(
            item=item,
            store=store,
            division=store.division,
            lot_no=lot,
            kind=K.CUSTOMER_RETURN,
            movement_date=credit_note.credit_date,
            quantity=quantity,
            value=value,
            journal_entry=entry if value else None,
            created_by=user,
        )
