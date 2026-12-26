"""The relationship map of a document: the documents before and after it, from the quotation
or purchase request to the payment, with the production jobs in between.

Three views of one document:

- "tree": every linked document (quotation, proforma, sales order, customer advance,
  production order, job order, delivery note, tax invoice, credit note, customer receipt;
  purchase request, purchase order, GRN, QC inspection, supplier invoice, supplier return,
  voucher, supplier payment);
- "posting": the journal entries the document posted, and their reversals;
- "items": the items (or the parts, on a quotation or order) on its lines.

Rights (rule 8): the map is built on the server and shows only what this user may open
today. A document is shown when the user has the area that opens its page and the document
is in the rows that page would show them (the same `visible()` the page uses). Documents
they cannot open are left out; when a chain runs through one, the two documents either side
are joined by a dashed line, and the map says how many were left out, nothing more.
"""

from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.apps import apps
from django.db.models import Model, QuerySet, Sum
from django.utils import timezone

from .access import effective_access, kept_from_money
from .models import User

MAX_NODES = 60
VIEWS = ("tree", "posting", "items")

# Lanes, top to bottom: what is sold, what is made, what is bought.
SALES, PRODUCTION, PURCHASING = "sales", "production", "purchasing"
# Customer advances get a row of their own under the sales documents, so the line from an
# order to its delivery notes never runs behind one.
MONEY = "money"


class MapError(Exception):
    pass


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    model: str
    lane: str
    stage: int  # the column, left to right
    areas: tuple[str, ...]  # any one of them, at View, opens the page
    visible: Callable[[User], QuerySet]
    money: bool = False  # kept from the Admin as on its page (owner's retest, Round 5)
    # The JournalEntry.source_type values its postings carry (source_id is its number).
    sources: tuple[str, ...] = ()

    def get_model(self) -> type[Model]:
        return apps.get_model(self.model)


def _visible(path: str) -> Callable[[User], QuerySet]:
    module, name = path.rsplit(".", 1)

    def rows(user: User) -> QuerySet:
        from importlib import import_module

        return getattr(import_module(module), name)(user)

    return rows


KINDS: dict[str, Kind] = {
    k.key: k
    for k in (
        Kind(
            "quotation",
            "Quotation",
            "sales.Quotation",
            SALES,
            0,
            ("sales",),
            _visible("apps.sales.services.visible"),
        ),
        Kind(
            "proforma",
            "Proforma invoice",
            "sales.ProformaInvoice",
            SALES,
            1,
            ("sales",),
            _visible("apps.sales.proformas.visible"),
        ),
        Kind(
            "sales_order",
            "Sales order",
            "sales.SalesOrder",
            SALES,
            2,
            ("sales",),
            _visible("apps.sales.orders.visible"),
        ),
        Kind(
            "customer_advance",
            "Customer advance",
            "sales.CustomerAdvance",
            MONEY,
            3,
            ("payments",),
            _visible("apps.sales.advances.visible"),
            sources=("customer_advance",),
        ),
        Kind(
            "delivery_note",
            "Delivery note",
            "sales.DeliveryNote",
            SALES,
            4,
            ("sales", "stores"),
            _visible("apps.sales.deliveries.visible"),
            sources=("delivery_note",),
        ),
        Kind(
            "tax_invoice",
            "Tax invoice",
            "sales.TaxInvoice",
            SALES,
            5,
            ("sales", "accounting"),
            _visible("apps.sales.invoices.visible"),
            sources=("tax_invoice", "customer_set_off"),
        ),
        Kind(
            "credit_note",
            "Credit note",
            "sales.CreditNote",
            SALES,
            6,
            ("sales", "accounting"),
            _visible("apps.sales.credit_notes.visible"),
            sources=("credit_note", "credit_note_return"),
        ),
        Kind(
            "customer_receipt",
            "Customer receipt",
            "sales.CustomerReceipt",
            SALES,
            6,
            ("payments",),
            _visible("apps.sales.receipts.visible"),
            sources=("customer_receipt", "cheque_return"),
        ),
        Kind(
            "production_order",
            "Production order",
            "production.ProductionOrder",
            PRODUCTION,
            3,
            ("production_planning", "stores"),
            _visible("apps.production.orders.visible"),
            sources=("order_cost",),
        ),
        Kind(
            "job_order",
            "Job order",
            "production.JobOrder",
            PRODUCTION,
            3,
            ("production_planning", "stores"),
            _visible("apps.production.jobs.visible"),
            sources=(
                "order_cost",
                "job_completion",
                "inter_division_mould",
                "inter_division_repair",
            ),
        ),
        Kind(
            "purchase_request",
            "Purchase request",
            "purchasing.PurchaseRequest",
            PURCHASING,
            0,
            ("purchasing", "stores"),
            _visible("apps.purchasing.requests.visible"),
        ),
        Kind(
            "purchase_order",
            "Purchase order",
            "purchasing.PurchaseOrder",
            PURCHASING,
            1,
            ("purchasing",),
            _visible("apps.purchasing.orders.visible"),
        ),
        Kind(
            "goods_receipt",
            "Goods received note",
            "inventory.GoodsReceipt",
            PURCHASING,
            2,
            ("stores",),
            _visible("apps.inventory.receipts.visible"),
            sources=("goods_receipt",),
        ),
        Kind(
            "inspection",
            "Incoming inspection",
            "inventory.IncomingInspection",
            PURCHASING,
            3,
            ("quality",),
            _visible("apps.inventory.inspections.visible"),
        ),
        Kind(
            "supplier_invoice",
            "Supplier invoice",
            "purchasing.SupplierInvoice",
            PURCHASING,
            4,
            ("vouchers",),
            _visible("apps.purchasing.invoices.visible"),
            money=True,
            sources=("supplier_invoice", "advance_set_off"),
        ),
        Kind(
            "supplier_return",
            "Supplier return",
            "purchasing.SupplierReturn",
            PURCHASING,
            4,
            ("stores",),
            _visible("apps.purchasing.returns.visible"),
            sources=("supplier_return",),
        ),
        Kind(
            "voucher",
            "Voucher",
            "vouchers.Voucher",
            PURCHASING,
            5,
            ("vouchers",),
            _visible("apps.vouchers.services.visible"),
            sources=("voucher_accrual",),
        ),
        Kind(
            "supplier_payment",
            "Supplier payment",
            "payments.SupplierPayment",
            PURCHASING,
            6,
            ("payments",),
            _visible("apps.payments.services.visible"),
            sources=("supplier_payment",),
        ),
    )
}

# Columns with words, for the screen: what each column of the map holds.
JOURNAL_KIND = "journal_entry"


def can_open_kind(user: User, kind: Kind) -> bool:
    access = effective_access(user)
    if not any(access.has(area, "view") for area in kind.areas):
        return False
    return not (kind.money and kept_from_money(user))


def find(user: User, key: str, pk: int) -> Model:
    """The document the map starts from, if this user may open it (else MapError: the
    view answers 404, so nobody learns a document exists that they may not see)."""
    kind = KINDS.get(key)
    if kind is None or not can_open_kind(user, kind):
        raise MapError("not found")
    found = kind.visible(user).filter(pk=pk).first()
    if found is None:
        raise MapError("not found")
    return found


# --- Links between documents ---------------------------------------------------------------

# An edge: (from key, from object, to key, to object, kind). "flow" is the paper trail;
# "cost" a supplier invoice or voucher line charged to a job; "revision" a later revision.
Node = tuple[str, int]


@dataclass
class Edge:
    source: Node
    target: Node
    kind: str = "flow"


_LINK_MODELS = (
    "inventory.GoodsReceipt",
    "inventory.IncomingInspection",
    "payments.SupplierPayment",
    "production.JobOrder",
    "production.ProductionOrder",
    "purchasing.DebitNote",
    "purchasing.PurchaseOrder",
    "purchasing.PurchaseRequest",
    "purchasing.SupplierInvoice",
    "purchasing.SupplierInvoiceLine",
    "purchasing.SupplierReturn",
    "sales.AdvanceSetOff",
    "sales.CreditNote",
    "sales.CustomerAdvance",
    "sales.DeliveryNote",
    "sales.ProformaInvoice",
    "sales.Quotation",
    "sales.SalesOrder",
    "sales.TaxInvoice",
    "vouchers.VoucherLine",
)


def _models() -> dict[str, type[Model]]:
    return {label.split(".")[1]: apps.get_model(label) for label in _LINK_MODELS}


def _ids(rows: Iterable) -> list[int]:
    return sorted({pk for pk in rows if pk is not None})


def links(key: str, obj: Model) -> list[Edge]:
    """The documents directly linked to one document, both ways."""
    m = _models()
    me: Node = (key, obj.pk)
    out: list[Edge] = []

    def to(other: str, pks: Iterable, kind: str = "flow"):
        out.extend(Edge(me, (other, pk), kind) for pk in _ids(pks))

    def frm(other: str, pks: Iterable, kind: str = "flow"):
        out.extend(Edge((other, pk), me, kind) for pk in _ids(pks))

    def values(model, field: str, **where):
        return model.objects.filter(**where).values_list(field, flat=True)

    if key == "quotation":
        frm("quotation", [obj.parent_id], "revision")
        to("quotation", values(m["Quotation"], "pk", parent=obj), "revision")
        to("proforma", values(m["ProformaInvoice"], "pk", quotation=obj))
        to("sales_order", values(m["SalesOrder"], "pk", quotation=obj, proforma__isnull=True))
        to(
            "customer_advance",
            values(
                m["CustomerAdvance"],
                "pk",
                quotation=obj,
                proforma__isnull=True,
                sales_order__isnull=True,
            ),
        )
    elif key == "proforma":
        if obj.sales_order_id:
            frm("sales_order", [obj.sales_order_id])
        else:
            frm("quotation", [obj.quotation_id])
        to("sales_order", values(m["SalesOrder"], "pk", proforma=obj))
        to(
            "customer_advance",
            values(m["CustomerAdvance"], "pk", proforma=obj, sales_order__isnull=True),
        )
    elif key == "sales_order":
        frm("proforma", [obj.proforma_id])
        if obj.proforma_id is None:
            frm("quotation", [obj.quotation_id])
        to("proforma", values(m["ProformaInvoice"], "pk", sales_order=obj))
        to("customer_advance", values(m["CustomerAdvance"], "pk", sales_order=obj))
        to("production_order", values(m["ProductionOrder"], "pk", sales_line__order=obj))
        to("job_order", values(m["JobOrder"], "pk", sales_line__order=obj))
        to("delivery_note", values(m["DeliveryNote"], "pk", order=obj))
        # An invoice comes from delivery notes; one without any (brought over at go-live)
        # hangs off its order.
        to("tax_invoice", values(m["TaxInvoice"], "pk", order=obj, lines__isnull=True))
    elif key == "customer_advance":
        if obj.sales_order_id:
            frm("sales_order", [obj.sales_order_id])
        elif obj.proforma_id:
            frm("proforma", [obj.proforma_id])
        else:
            frm("quotation", [obj.quotation_id])
        to("tax_invoice", values(m["AdvanceSetOff"], "invoice_id", advance=obj))
        frm("credit_note", values(m["CreditNote"], "pk", advance=obj))
    elif key == "production_order" or key == "job_order":
        frm("sales_order", [obj.sales_line.order_id if obj.sales_line_id else None])
        field = "production_order" if key == "production_order" else "job"
        frm(
            "supplier_invoice",
            apps.get_model("purchasing.SupplierInvoiceLine")
            .objects.filter(**{field: obj})
            .values_list("invoice_id", flat=True),
            "cost",
        )
        frm(
            "voucher",
            m["VoucherLine"]
            .objects.filter(**{field: obj})
            .exclude(voucher__status="deleted")
            .values_list("voucher_id", flat=True),
            "cost",
        )
    elif key == "delivery_note":
        frm("sales_order", [obj.order_id])
        to("tax_invoice", values(m["TaxInvoice"], "pk", lines__delivery_line__note=obj))
    elif key == "tax_invoice":
        notes = _ids(values(m["DeliveryNote"], "pk", lines__invoice_line__invoice=obj))
        frm("delivery_note", notes)
        if not notes:
            frm("sales_order", [obj.order_id])
        frm("customer_advance", values(m["AdvanceSetOff"], "advance_id", invoice=obj))
        to("credit_note", values(m["CreditNote"], "pk", invoice=obj))
        to("customer_receipt", obj.receipt_allocations.values_list("receipt_id", flat=True))
    elif key == "credit_note":
        frm("tax_invoice", [obj.invoice_id])
        to("customer_advance", [obj.advance_id])
    elif key == "customer_receipt":
        frm("tax_invoice", obj.allocations.values_list("invoice_id", flat=True))
    elif key == "purchase_request":
        to("purchase_order", [obj.purchase_order_id])
    elif key == "purchase_order":
        frm("purchase_order", [obj.parent_id], "revision")
        to("purchase_order", values(m["PurchaseOrder"], "pk", parent=obj), "revision")
        frm("purchase_request", values(m["PurchaseRequest"], "pk", purchase_order=obj))
        to("goods_receipt", values(m["GoodsReceipt"], "pk", purchase_order=obj))
        to(
            "voucher",
            m["VoucherLine"]
            .objects.filter(advance_order=obj)
            .exclude(voucher__status="deleted")
            .values_list("voucher_id", flat=True),
        )
    elif key == "goods_receipt":
        frm("purchase_order", [obj.purchase_order_id])
        to("inspection", values(m["IncomingInspection"], "pk", line__receipt=obj, automatic=False))
        to("supplier_invoice", values(m["SupplierInvoice"], "pk", lines__grn_line__receipt=obj))
        to("supplier_return", values(m["SupplierReturn"], "pk", receipt=obj))
    elif key == "inspection":
        frm("goods_receipt", [obj.line.receipt_id])
    elif key == "supplier_invoice":
        frm("goods_receipt", values(m["GoodsReceipt"], "pk", lines__invoice_lines__invoice=obj))
        frm("supplier_return", values(m["DebitNote"], "supplier_return_id", invoice=obj))
        to("production_order", obj.lines.values_list("production_order_id", flat=True), "cost")
        to("job_order", obj.lines.values_list("job_id", flat=True), "cost")
        to(
            "voucher",
            m["VoucherLine"]
            .objects.filter(supplier_invoice=obj)
            .exclude(voucher__status="deleted")
            .values_list("voucher_id", flat=True),
        )
    elif key == "supplier_return":
        frm("goods_receipt", [obj.receipt_id])
        to("supplier_invoice", values(m["DebitNote"], "invoice_id", supplier_return=obj))
    elif key == "voucher":
        lines = m["VoucherLine"].objects.filter(voucher=obj)
        frm("supplier_invoice", lines.values_list("supplier_invoice_id", flat=True))
        frm("purchase_order", lines.values_list("advance_order_id", flat=True))
        to("production_order", lines.values_list("production_order_id", flat=True), "cost")
        to("job_order", lines.values_list("job_id", flat=True), "cost")
        frm("voucher", [obj.parent_id], "revision")
        to("supplier_payment", values(m["SupplierPayment"], "pk", voucher=obj))
    elif key == "supplier_payment":
        frm("voucher", [obj.voucher_id])
    return out


def _load(nodes: Iterable[Node]) -> dict[Node, Model]:
    wanted: dict[str, set[int]] = defaultdict(set)
    for key, pk in nodes:
        wanted[key].add(pk)
    found: dict[Node, Model] = {}
    for key, pks in wanted.items():
        for obj in KINDS[key].get_model().objects.filter(pk__in=pks):
            found[(key, obj.pk)] = obj
    return found


def _walk(start: Node, first: Model) -> tuple[dict[Node, Model], list[Edge], bool]:
    """Every document linked to the start, breadth first, up to MAX_NODES. A job reached
    through a cost line is shown but not followed: one supplier invoice can carry costs of
    many jobs, and their own orders are another story."""
    objects: dict[Node, Model] = {start: first}
    edges: dict[tuple[Node, Node], Edge] = {}
    queue: deque[Node] = deque([start])
    side: set[Node] = set()
    cut = False
    while queue:
        node = queue.popleft()
        if node in side:
            continue
        found = links(node[0], objects[node])
        new = [n for e in found for n in (e.source, e.target) if n not in objects]
        loaded = _load(dict.fromkeys(new))
        for edge in found:
            for n in (edge.source, edge.target):
                if n in objects:
                    continue
                if n not in loaded:
                    break
                if len(objects) >= MAX_NODES:
                    cut = True
                    break
                objects[n] = loaded[n]
                queue.append(n)
                if edge.kind == "cost":
                    side.add(n)
            else:
                edges.setdefault((edge.source, edge.target), edge)
    return objects, list(edges.values()), cut


def _shown(user: User, nodes: Iterable[Node]) -> set[Node]:
    """The documents this user may open, checked as their pages check them."""
    wanted: dict[str, set[int]] = defaultdict(set)
    for key, pk in nodes:
        wanted[key].add(pk)
    shown: set[Node] = set()
    for key, pks in wanted.items():
        kind = KINDS[key]
        if not can_open_kind(user, kind):
            continue
        for pk in kind.visible(user).filter(pk__in=pks).values_list("pk", flat=True):
            shown.add((key, pk))
    return shown


def _bridge(edges: list[Edge], shown: set[Node]) -> list[Edge]:
    """Edges between documents the user may open; a chain through documents they may not
    open becomes one dashed edge ("through"), so the map still reads left to right."""
    after: dict[Node, list[Edge]] = defaultdict(list)
    for e in edges:
        after[e.source].append(e)
    kept: dict[tuple[Node, Node], Edge] = {}
    for e in edges:
        if e.source in shown and e.target in shown:
            kept[(e.source, e.target)] = e
    for start in shown:
        seen: set[Node] = set()
        stack = [e.target for e in after[start] if e.target not in shown]
        while stack:
            n = stack.pop()
            if n in seen:
                continue
            seen.add(n)
            for e in after[n]:
                if e.target in shown:
                    if e.target != start:
                        kept.setdefault((start, e.target), Edge(start, e.target, "through"))
                else:
                    stack.append(e.target)
    return list(kept.values())


# --- What a box shows -------------------------------------------------------------------------


def _money(value) -> str:
    return f"{Decimal(value or 0):.2f}"


def _qty(value) -> str:
    # Round 10 retest: "15000 pcs" read badly beside "LKR 85,500.07"; group the thousands.
    return f"{Decimal(value or 0).normalize():,f}"


def _status(obj) -> str:
    return obj.get_status_display() if hasattr(obj, "get_status_display") else ""


def describe(key: str, obj: Model, user: User) -> dict:
    """number, date, amount, party and a short detail line for one document's box."""
    row = {
        "number": getattr(obj, "number", "") or "",
        "date": None,
        "amount": None,
        "currency": "",
        "status": obj.status if hasattr(obj, "status") else "",
        "status_label": _status(obj),
        "party": "",
        "detail": "",
        "url": "",
    }

    def money(amount, currency):
        row["amount"] = _money(amount)
        row["currency"] = currency.code if currency is not None else "LKR"

    if key == "quotation":
        row.update(
            number=obj.label,
            date=obj.quote_date,
            party=obj.customer.name,
            url=f"/quotations/{obj.pk}",
        )
        money(obj.total_amount, obj.currency)
    elif key == "proforma":
        row.update(date=obj.issue_date, party=obj.customer.name, url=f"/proformas/{obj.pk}")
        money(obj.total_amount, obj.currency)
    elif key == "sales_order":
        row.update(
            date=obj.order_date,
            party=obj.customer.name,
            url=f"/sales-orders/{obj.pk}",
            detail=f"Customer PO {obj.customer_po}" if obj.customer_po else "",
        )
        money(obj.total_amount, obj.currency)
    elif key == "customer_advance":
        row.update(date=obj.receipt_date, party=obj.customer.name, url=f"/advances/{obj.pk}")
        money(obj.amount, obj.currency)
    elif key == "delivery_note":
        quantity = obj.lines.aggregate(total=Sum("quantity"))["total"]
        row.update(
            date=obj.delivery_date,
            party=obj.order.customer.name,
            url=f"/delivery-notes/{obj.pk}",
            detail=f"{_qty(quantity)} pcs" if quantity else "",
        )
    elif key == "tax_invoice":
        from apps.sales.receipts import payment_label

        row.update(
            date=obj.invoice_date,
            party=obj.customer.name,
            url=f"/tax-invoices/{obj.pk}",
            status_label=payment_label(obj),
        )
        money(obj.total_amount, obj.currency)
    elif key == "credit_note":
        row.update(
            date=obj.credit_date,
            party=obj.customer.name,
            url=f"/credit-notes/{obj.pk}",
            detail=obj.get_kind_display(),
        )
        money(obj.total_amount, obj.invoice.currency)
    elif key == "customer_receipt":
        row.update(
            date=obj.receipt_date,
            party=obj.customer.name,
            url=f"/receipts/{obj.pk}",
            detail=obj.get_method_display(),
        )
        money(obj.amount, obj.currency)
    elif key == "production_order":
        row.update(
            # Round 10 retest: the UTC date showed the day before before 05:30 Sri Lanka time.
            date=timezone.localdate(obj.created_at),
            url=f"/production-orders?order={obj.pk}",
            detail=f"{obj.item.code} × {_qty(obj.quantity)}",
        )
    elif key == "job_order":
        what = obj.item.code if obj.item_id else obj.description
        row.update(
            # Round 10: the date the job was made, like every other box (it showed the due
            # date); the due date is in the detail.
            date=timezone.localdate(obj.created_at),
            url=f"/job-orders?job={obj.pk}",
            detail=f"{what} × {_qty(obj.quantity)}, due {obj.due_date:%Y-%m-%d}",
        )
    elif key == "purchase_request":
        row.update(
            date=timezone.localdate(obj.created_at),
            url=f"/purchase-requests/{obj.pk}",
            party=obj.supplier.name if obj.supplier_id else "",
        )
    elif key == "purchase_order":
        row.update(
            number=obj.label,
            date=obj.po_date,
            party=obj.supplier.name,
            url=f"/purchase-orders/{obj.pk}",
        )
        money(obj.total_amount, obj.currency)
    elif key == "goods_receipt":
        row.update(date=obj.receipt_date, party=obj.supplier.name, url=f"/goods-receipts/{obj.pk}")
    elif key == "inspection":
        line = obj.line
        row.update(
            number=f"QC {line.receipt.number}",
            date=line.receipt.receipt_date,
            url=f"/inspections/{obj.pk}",
            detail=f"{line.item.code}: {_qty(obj.accepted_quantity)} accepted, "
            f"{_qty(obj.rejected_quantity)} rejected",
        )
        if obj.decision:
            row.update(status=obj.decision, status_label=obj.get_decision_display())
    elif key == "supplier_invoice":
        row.update(
            date=obj.invoice_date,
            party=obj.supplier.name,
            url=f"/supplier-invoices/{obj.pk}",
            detail=f"Supplier's no. {obj.invoice_no}" if obj.invoice_no else "",
        )
        money(obj.total_amount, obj.currency)
    elif key == "supplier_return":
        row.update(
            date=obj.return_date,
            party=obj.supplier.name,
            url=f"/supplier-returns/{obj.pk}",
            detail=obj.get_kind_display(),
        )
    elif key == "voucher":
        row.update(
            date=obj.voucher_date,
            party=obj.payee.name if obj.payee_id else "",
            url=f"/vouchers/{obj.pk}",
        )
        money(obj.total_amount, None)
    elif key == "supplier_payment":
        row.update(
            date=obj.payment_date,
            party=obj.voucher.payee.name if obj.voucher.payee_id else "",
            detail=obj.get_method_display(),
            status="cancelled" if obj.cancelled else "paid",
            status_label="Cancelled" if obj.cancelled else "Paid",
        )
        money(obj.amount, obj.currency)
        # A payment opens on its voucher, where the invoice scans are (as in the journal).
        from apps.vouchers import services as vouchers

        if vouchers.visible(user).filter(pk=obj.voucher_id).exists():
            row["url"] = f"/vouchers/{obj.voucher_id}"
    if not row["number"]:
        row["number"] = "Draft"
    if row["date"] is not None:
        row["date"] = row["date"].isoformat()
    return row


def _box(key: str, obj: Model, user: User, start: Node) -> dict:
    kind = KINDS[key]
    return {
        "id": f"{key}:{obj.pk}",
        "kind": key,
        "kind_label": kind.label,
        "pk": obj.pk,
        "lane": kind.lane,
        "stage": kind.stage,
        "start": (key, obj.pk) == start,
        **describe(key, obj, user),
    }


def _edge(e: Edge) -> dict:
    return {
        "from": f"{e.source[0]}:{e.source[1]}",
        "to": f"{e.target[0]}:{e.target[1]}",
        "kind": e.kind,
    }


# --- The three views ------------------------------------------------------------------------


def tree(user: User, key: str, obj: Model) -> dict:
    start: Node = (key, obj.pk)
    objects, edges, cut = _walk(start, obj)
    shown = _shown(user, objects) | {start}
    return {
        "nodes": [_box(k, objects[(k, pk)], user, start) for k, pk in objects if (k, pk) in shown],
        "edges": [_edge(e) for e in _bridge(edges, shown)],
        "hidden": len(objects) - len(shown),
        "cut": cut,
    }


def _entries_of(key: str, obj: Model):
    from django.db.models import Q

    from apps.accounting.models import JournalEntry

    ids = set()
    for field in ("journal_entry", "return_entry", "accrual_entry", "cost_entry"):
        pk = getattr(obj, f"{field}_id", None)
        if pk:
            ids.add(pk)
    sources = KINDS[key].sources
    number = getattr(obj, "number", "")
    query = Q(pk__in=ids)
    if sources and number:
        query |= Q(source_type__in=sources, source_id=number)
    if key == "supplier_invoice":  # supplier returns' debit notes against it
        from apps.purchasing.models import DebitNote

        query |= Q(pk__in=DebitNote.objects.filter(invoice=obj).values("journal_entry_id"))
    found = JournalEntry.objects.filter(query).distinct()
    # And the entries that reversed them (rule 3: a correction is a reversing entry).
    return JournalEntry.objects.filter(Q(pk__in=found) | Q(reversal_of__in=found)).distinct()


def posting(user: User, key: str, obj: Model) -> dict:
    start = _box(key, obj, user, (key, obj.pk)) | {"stage": 0}  # the entries to its right
    if not effective_access(user).has("accounting", "view"):
        # The journal is Accounts' (JournalLink): others see that there is nothing to show.
        return {"nodes": [start], "edges": [], "hidden": 0, "cut": False, "journal_closed": True}
    nodes, edges = [start], []
    entries = (
        _entries_of(key, obj).annotate(total=Sum("lines__debit")).order_by("entry_date", "number")
    )
    for entry in entries:
        nid = f"{JOURNAL_KIND}:{entry.pk}"
        nodes.append(
            {
                "id": nid,
                "kind": JOURNAL_KIND,
                "kind_label": "Reversing entry" if entry.reversal_of_id else "Journal entry",
                "pk": entry.pk,
                "lane": start["lane"],
                "stage": 1 if entry.reversal_of_id is None else 2,
                "start": False,
                "number": entry.number,
                "date": entry.entry_date.isoformat(),
                "amount": _money(entry.total),
                "currency": "LKR",
                "status": "posted",
                "status_label": "Posted",
                "party": "",
                "detail": entry.narration,
                "url": f"/journal?q={entry.number}",
            }
        )
        source = (
            f"{JOURNAL_KIND}:{entry.reversal_of_id}"
            if entry.reversal_of_id and entries.filter(pk=entry.reversal_of_id).exists()
            else start["id"]
        )
        edges.append({"from": source, "to": nid, "kind": "flow"})
    return {"nodes": nodes, "edges": edges, "hidden": 0, "cut": False}


def _lines_of(key: str, obj: Model) -> list[tuple[object, str, Decimal]]:
    """(item or None, words, quantity) for each line of the document."""
    if key in ("quotation", "proforma", "sales_order"):
        return [
            (None, " ".join(x for x in (line.description, line.drawing_no) if x), line.quantity)
            for line in obj.lines.order_by("line_no")
        ]
    if key == "delivery_note":
        return [(ln.item, "", ln.quantity) for ln in obj.lines.select_related("item")]
    if key == "tax_invoice":
        return [
            (ln.delivery_line.item if ln.delivery_line else None, ln.description, ln.quantity)
            for ln in obj.lines.select_related("delivery_line__item").order_by("line_no")
        ]
    if key == "credit_note":
        return [
            (
                ln.invoice_line.delivery_line.item if ln.invoice_line.delivery_line else None,
                ln.invoice_line.description,
                ln.quantity,
            )
            for ln in obj.lines.select_related("invoice_line__delivery_line__item")
        ]
    if key in ("production_order", "job_order"):
        return [(obj.item, "" if obj.item_id else obj.description, obj.quantity)]
    if key in ("purchase_request", "purchase_order"):
        return [(ln.item, "", ln.quantity) for ln in obj.lines.select_related("item")]
    if key == "goods_receipt":
        return [(ln.item, "", ln.received_quantity) for ln in obj.lines.select_related("item")]
    if key == "inspection":
        return [(obj.line.item, "", obj.line.received_quantity)]
    if key == "supplier_invoice":
        return [(ln.item, "", ln.quantity) for ln in obj.lines.select_related("item")]
    if key == "supplier_return":
        return [
            (ln.grn_line.item, "", ln.quantity) for ln in obj.lines.select_related("grn_line__item")
        ]
    return []


def items(user: User, key: str, obj: Model) -> dict:
    from apps.inventory import items as item_rules

    start = _box(key, obj, user, (key, obj.pk)) | {"stage": 1}  # the items to its left
    opens = item_rules.can_view(user)
    nodes, edges = [start], []
    merged: dict[str, dict] = {}
    for item, words, quantity in _lines_of(key, obj):
        nid = f"item:{item.pk}" if item is not None else f"part:{len(merged) + 1}"
        if nid in merged:
            merged[nid]["quantity"] += quantity
            continue
        merged[nid] = {
            "id": nid,
            "kind": "item" if item is not None else "part",
            "kind_label": "Item" if item is not None else "Part",
            "pk": item.pk if item is not None else None,
            "lane": start["lane"],
            "stage": 0,
            "start": False,
            "number": item.code if item is not None else "",
            "date": None,
            "amount": None,
            "currency": "",
            "status": "",
            "status_label": "",
            "party": "",
            "detail": item.name if item is not None else words,
            "quantity": quantity,
            "url": f"/stock?item={item.pk}" if item is not None and opens else "",
        }
    for node in merged.values():
        node["quantity"] = _qty(node["quantity"])
        nodes.append(node)
        edges.append({"from": node["id"], "to": start["id"], "kind": "flow"})
    return {"nodes": nodes, "edges": edges, "hidden": 0, "cut": False}


def build(user: User, key: str, pk: int, view: str = "tree") -> dict:
    if view not in VIEWS:
        raise MapError("not found")
    obj = find(user, key, pk)
    made = {"tree": tree, "posting": posting, "items": items}[view](user, key, obj)
    start = next(n for n in made["nodes"] if n["start"])
    return {
        "view": view,
        "start": start["id"],
        "title": f"{start['kind_label']} {start['number']}",
        **made,
    }
