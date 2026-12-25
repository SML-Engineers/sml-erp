"""The details behind a linked value: the small arrow beside a customer, supplier, item or
account on any page opens a panel with more about it (owner, 25 Dec 2026, like the link
arrows in SAP Business One). From the panel the person can go a step deeper, e.g. a
customer, then the open invoices behind its balance, then an invoice.

Each panel is built here, for one user: what they may not open today is left out, and a
panel they may not see at all is refused (CLAUDE.md rule 8). Every figure comes from the
same calculation as its report (receivables and payables aging, stock on hand, the ledger),
so the panel and the report always agree.
"""

from datetime import date
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.access import division_scope, effective_access, kept_from_money
from apps.core.models import User
from apps.inventory import items as item_rules
from apps.inventory import stock
from apps.inventory.models import Item, StockMovement, Store
from apps.masters.models import Customer, Supplier
from apps.production import costs
from apps.purchasing import orders as purchase_orders
from apps.purchasing import payables
from apps.purchasing.models import PurchaseOrder, PurchaseOrderLine
from apps.sales import invoices, orders, receivables
from apps.sales.models import SalesOrder

from . import sources
from .catalogue import TYPES
from .models import Account, JournalLine

ZERO = Decimal("0.00")
RECENT = 10  # rows of each list in a panel; the full page has the rest


class NotAllowed(Exception):
    """The user may not see this panel."""


def _money(value) -> str | None:
    return None if value is None else f"{value:.2f}"


def _quantity(value: Decimal) -> str:
    return f"{value.normalize():f}"


# --- Who may see which panel -------------------------------------------------------------------


def can_see_customer(user: User) -> bool:
    """As the customer list and statements: Sales or Accounting, View."""
    return invoices.can_view(user)


def can_see_supplier(user: User) -> bool:
    """Anyone who works with suppliers: the payee list, purchasing, vouchers or accounts."""
    access = effective_access(user)
    return any(
        access.has(area, "view") for area in ("payees", "purchasing", "vouchers", "accounting")
    )


def can_see_item(user: User) -> bool:
    return item_rules.can_view(user)


def can_see_account(user: User) -> bool:
    return effective_access(user).has("accounting", "view")


ALLOWED = {
    "customer": can_see_customer,
    "customer-balance": can_see_customer,
    "supplier": can_see_supplier,
    "supplier-balance": payables.can_view,
    "item": can_see_item,
    "account": can_see_account,
}


def _require(allowed: bool) -> None:
    if not allowed:
        raise NotAllowed("You do not have access to these details.")


# --- Customer ----------------------------------------------------------------------------------


# Orders not yet finished: a delivered order is open until it is invoiced and completed.
OPEN_ORDER = (
    SalesOrder.Status.AWAITING_APPROVAL,
    SalesOrder.Status.OPEN,
    SalesOrder.Status.PARTLY_DELIVERED,
    SalesOrder.Status.DELIVERED,
)


def customer(user: User, customer: Customer, today: date | None = None) -> dict:
    _require(can_see_customer(user))
    today = today or timezone.localdate()
    owed = receivables.open_items(user, today, customer)
    overdue = [i for i in owed if i["days_overdue"] > 0]
    ledger = receivables.aging(user, today, customer)
    body = {
        "kind": "customer",
        "id": customer.pk,
        "code": customer.code,
        "name": customer.name,
        "is_active": customer.is_active,
        "phone": customer.phone,
        "email": customer.email,
        "address": customer.billing_address,
        "currency": customer.currency.code,
        "payment_terms_days": customer.payment_terms_days,
        "credit_limit": _money(customer.credit_limit),
        "vat_no": customer.vat_no,
        "balance": {
            # What the customer owes on the invoices this user may see, in LKR.
            "open": _money(sum((i["open_lkr"] for i in owed), ZERO)),
            "open_count": len(owed),
            "overdue": _money(sum((i["open_lkr"] for i in overdue), ZERO)),
            "overdue_count": len(overdue),
            "ledger": ledger[0]["ledger"] if ledger else "0.00",
        },
        "open_orders": None,
        "page": f"/receivables/{customer.pk}",
    }
    if effective_access(user).has("sales", "view"):
        rows = (
            orders.visible(user)
            .filter(customer=customer, status__in=OPEN_ORDER)
            .select_related("currency")
            .order_by("-order_date", "-id")
        )
        body["open_orders"] = [
            {
                "id": o.pk,
                "number": o.number,
                "date": o.order_date,
                "status": o.status,
                "status_label": o.get_status_display(),
                "currency": o.currency.code,
                "total": _money(o.total_amount),
                "link": f"/sales-orders/{o.pk}",
            }
            for o in rows[:RECENT]
        ]
    return body


def customer_open_invoices(user: User, customer: Customer, today: date | None = None) -> dict:
    """The invoices behind the customer's balance, oldest first."""
    _require(can_see_customer(user))
    today = today or timezone.localdate()
    rows = receivables.open_items(user, today, customer)
    return {
        "kind": "customer-balance",
        "id": customer.pk,
        "code": customer.code,
        "name": customer.name,
        "total": _money(sum((i["open_lkr"] for i in rows), ZERO)),
        "rows": [
            {
                "id": i["invoice"].pk,
                "number": i["invoice"].number,
                "date": i["invoice"].invoice_date,
                "due_date": i["invoice"].due_date,
                "currency": i["invoice"].currency.code,
                "total": _money(i["invoice"].total_amount),
                "open": _money(i["open"]),
                "open_lkr": _money(i["open_lkr"]),
                "days_overdue": i["days_overdue"],
                "link": f"/tax-invoices/{i['invoice'].pk}",
            }
            for i in rows
        ],
        "page": f"/receivables/{customer.pk}",
    }


# --- Supplier ----------------------------------------------------------------------------------


OPEN_PO = (
    PurchaseOrder.Status.AWAITING_APPROVAL,
    PurchaseOrder.Status.APPROVED,
    PurchaseOrder.Status.PARTLY_RECEIVED,
)


def supplier(user: User, supplier: Supplier, today: date | None = None) -> dict:
    _require(can_see_supplier(user))
    today = today or timezone.localdate()
    body = {
        "kind": "supplier",
        "id": supplier.pk,
        "code": supplier.code,
        "name": supplier.name,
        "is_active": supplier.is_active,
        "category": supplier.get_category_display(),
        "phone": supplier.phone,
        "email": supplier.email,
        "address": supplier.address,
        "contact_person": supplier.contact_person,
        "contact_phone": supplier.contact_phone,
        "currency": supplier.currency.code,
        "payment_terms_days": supplier.payment_terms_days,
        "vat_no": supplier.vat_no,
        # What we owe is money: only for those who see payables (not the Admin kept from
        # money, spec 1.1).
        "balance": None,
        "open_orders": None,
        "page": None,
    }
    if payables.can_view(user):
        owed = payables.open_items(today, user=user, supplier=supplier)
        overdue = [i for i in owed if i["days_overdue"] > 0]
        body["balance"] = {
            "open": _money(sum((i["open"] for i in owed), ZERO)),
            "open_count": len(owed),
            "overdue": _money(sum((i["open"] for i in overdue), ZERO)),
            "overdue_count": len(overdue),
        }
        body["page"] = f"/payables?supplier={supplier.pk}"
    if effective_access(user).has("purchasing", "view"):
        rows = (
            purchase_orders.visible(user)
            .filter(supplier=supplier, status__in=OPEN_PO)
            .select_related("currency")
            .order_by("-po_date", "-id")
        )
        body["open_orders"] = [
            {
                "id": o.pk,
                "number": o.number,
                "date": o.po_date,
                "status": o.status,
                "status_label": o.get_status_display(),
                "currency": o.currency.code,
                "total": None if kept_from_money(user) else _money(o.total_amount),
                "link": f"/purchase-orders/{o.pk}",
            }
            for o in rows[:RECENT]
        ]
    return body


def supplier_open_bills(user: User, supplier: Supplier, today: date | None = None) -> dict:
    """The supplier invoices and voucher lines behind what we owe, oldest first."""
    _require(payables.can_view(user))
    today = today or timezone.localdate()
    rows = payables.open_items(today, user=user, supplier=supplier)
    return {
        "kind": "supplier-balance",
        "id": supplier.pk,
        "code": supplier.code,
        "name": supplier.name,
        "total": _money(sum((i["open"] for i in rows), ZERO)),
        "rows": [
            {
                "number": i["document"],
                "reference": i["reference"],
                "date": i["date"],
                "due_date": i["due_date"],
                "total": _money(i["total"]),
                "open": _money(i["open"]),
                "days_overdue": i["days_overdue"],
                "link": i["link"],
            }
            for i in rows
        ],
        "page": f"/payables?supplier={supplier.pk}",
    }


# --- Item --------------------------------------------------------------------------------------


def item(user: User, item: Item) -> dict:
    _require(can_see_item(user))
    access = effective_access(user)
    body = {
        "kind": "item",
        "id": item.pk,
        "code": item.code,
        "name": item.name,
        "is_active": item.is_active,
        "description": item.description,
        "category": item.get_category_display(),
        "unit": item.unit,
        "is_stock": item.is_stock,
        "stock": None,
        "stock_total": None,
        "sees_values": False,
        "on_order": None,
        "last_prices": None,
        "page": f"/stock?item={item.pk}",
    }
    if access.has("stores", "view"):
        moves = StockMovement.objects.filter(item=item, division__in=division_scope(user))
        found = stock.balances(moves)
        stores = Store.objects.select_related("division").in_bulk({r["store"] for r in found})
        sees = costs.can_see(user)
        body["sees_values"] = sees
        body["stock"] = [
            {
                "store": stores[r["store"]].code,
                "store_name": stores[r["store"]].name,
                "kind": stores[r["store"]].kind,
                "division": stores[r["store"]].division.code,
                "quantity": _quantity(r["quantity"]),
                "value": _money(r["value"]) if sees else None,
            }
            for r in found
            if r["quantity"]
        ]
        main = [r for r in found if stores[r["store"]].kind == Store.Kind.MAIN]
        body["stock_total"] = _quantity(sum((r["quantity"] for r in main), Decimal("0")))
    if access.has("purchasing", "view"):
        lines = (
            PurchaseOrderLine.objects.filter(item=item, order__in=purchase_orders.visible(user))
            .select_related("order__supplier", "order__currency")
            .order_by("-order__po_date", "-order_id")
        )
        open_lines = lines.filter(order__status__in=OPEN_PO)
        body["on_order"] = [
            {
                "id": line.order_id,
                "number": line.order.number,
                "supplier": line.order.supplier.name,
                "supplier_id": line.order.supplier_id,
                "date": line.order.po_date,
                "delivery_date": line.order.delivery_date,
                "ordered": _quantity(line.quantity),
                "received": _quantity(line.received_quantity),
                "link": f"/purchase-orders/{line.order_id}",
            }
            for line in open_lines[:RECENT]
        ]
        if not kept_from_money(user):
            bought = lines.exclude(
                order__status__in=[
                    PurchaseOrder.Status.DRAFT,
                    PurchaseOrder.Status.CANCELLED,
                    PurchaseOrder.Status.REVISED,
                ]
            )
            body["last_prices"] = [
                {
                    "id": line.order_id,
                    "number": line.order.number,
                    "supplier": line.order.supplier.name,
                    "supplier_id": line.order.supplier_id,
                    "date": line.order.po_date,
                    "currency": line.order.currency.code,
                    "unit_price": _money(line.unit_price),
                    "quantity": _quantity(line.quantity),
                    "link": f"/purchase-orders/{line.order_id}",
                }
                for line in bought[:5]
            ]
    return body


# --- Ledger account ----------------------------------------------------------------------------


def _family(account: Account) -> list[int]:
    """The account, its sub-accounts at any depth, and accounts merged into any of them."""
    found, todo = [], [account.pk]
    while todo:
        found += todo
        todo = list(
            Account.objects.filter(Q(parent__in=todo) | Q(merged_into__in=todo))
            .exclude(pk__in=found)
            .values_list("pk", flat=True)
        )
    return found


def account(user: User, account: Account, today: date | None = None) -> dict:
    _require(can_see_account(user))
    today = today or timezone.localdate()
    family = _family(account)
    lines = JournalLine.objects.filter(account__in=family, entry__entry_date__lte=today)
    totals = lines.aggregate(debit=Sum("debit"), credit=Sum("credit"))
    debit, credit = totals["debit"] or ZERO, totals["credit"] or ZERO
    label, _section, normal = TYPES.get(account.account_type, (account.account_type, "", "debit"))
    recent = list(
        lines.select_related("entry", "account", "customer", "supplier", "division").order_by(
            "-entry__entry_date", "-entry__number", "-line_no"
        )[:RECENT]
    )
    pages = sources.paths({(x.entry.source_type, x.entry.source_id) for x in recent})
    return {
        "kind": "account",
        "id": account.pk,
        "number": account.number,
        "name": account.name,
        "is_active": account.is_active,
        "type": label,
        "description": account.description,
        "includes_sub_accounts": len(family) > 1,
        # Shown as the account normally runs: debit for assets and costs, credit otherwise.
        "normal": normal,
        "balance": _money(debit - credit if normal == "debit" else credit - debit),
        "debit": _money(debit),
        "credit": _money(credit),
        "recent": [
            {
                "entry_id": x.entry_id,
                "number": x.entry.number,
                "date": x.entry.entry_date,
                "description": x.description or x.entry.narration,
                "account": None if x.account_id == account.pk else x.account.name,
                "division": x.division.code if x.division_id else None,
                "customer": None
                if x.customer_id is None
                else {"id": x.customer_id, "name": x.customer.name},
                "supplier": None
                if x.supplier_id is None
                else {"id": x.supplier_id, "name": x.supplier.name},
                "debit": _money(x.debit),
                "credit": _money(x.credit),
                "source_page": pages.get((x.entry.source_type, x.entry.source_id)),
            }
            for x in recent
        ],
        "page": f"/journal?account={account.pk}",
    }
