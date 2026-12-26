"""One search box for everything (owner, 25 Dec 2026, from the SAP Business One demo).

Type a name or number on any page and find the matching customers, suppliers, items and
documents, grouped by kind. Each kind is searched only through the same `visible()` rule its
own list page uses, and only for users who may open that list (rule 8), so the search never
shows a record the user could not already find on its page: other divisions, other people's
quotations for a sales executive, money for an Admin kept apart from it, and so on.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import reduce
from operator import or_
from urllib.parse import quote

from django.db.models import Model, Q, QuerySet
from django.utils import timezone

from .access import effective_access, kept_from_money
from .models import User

MIN_LENGTH = 2
MAX_TERMS = 5
PER_KIND = 5


@dataclass(frozen=True)
class Kind:
    key: str
    # Any of these areas at View opens the kind's list page (the view's access_area and
    # access_also_area).
    areas: tuple[str, ...]
    rows: Callable[[User], QuerySet]
    fields: tuple[str, ...]
    show: Callable[[Model], dict]
    # Fields reached through a to-many join (lines, contacts): the rows need .distinct().
    many: bool = False
    extra_check: Callable[[User], bool] | None = None

    def allowed(self, user: User) -> bool:
        access = effective_access(user)
        if not any(access.has(area, "view") for area in self.areas):
            return False
        return self.extra_check is None or self.extra_check(user)


def _terms(text: str) -> list[str]:
    words = [w for w in (text or "").split() if w]
    return words[:MAX_TERMS]


def _matching(rows: QuerySet, fields: Iterable[str], terms: list[str]) -> QuerySet:
    """Every word must appear in at least one of the fields (in any order)."""
    for term in terms:
        rows = rows.filter(reduce(or_, (Q(**{f"{f}__icontains": term}) for f in fields)))
    return rows


def _status(obj) -> str:
    display = getattr(obj, "get_status_display", None)
    return display() if display else ""


def _party(party) -> str:
    return f"{party.name} ({party.code})" if party else ""


# --- What each kind shows ---------------------------------------------------------------


def _row(obj, title, subtitle="", day=None, url="", status=None) -> dict:
    return {
        "id": obj.pk,
        "title": title,
        "subtitle": subtitle,
        "status": _status(obj) if status is None else status,
        "date": day,
        "url": url,
    }


def _master_url(page: str, obj) -> str:
    """The list page, narrowed to the record by its code, with the record open."""
    url = f"/{page}?q={quote(obj.code)}&open={obj.pk}"
    return url if obj.is_active else f"{url}&inactive=1"


def _inactive(obj) -> str:
    return "" if obj.is_active else "Deactivated"


def _customer(c):
    return _row(c, c.name, c.code, url=_master_url("customers", c), status=_inactive(c))


def _supplier(s):
    return _row(
        s,
        s.name,
        f"{s.code} · {s.get_category_display()}",
        url=_master_url("payees", s),
        status=_inactive(s),
    )


def _item(i):
    return _row(
        i,
        f"{i.code} {i.name}",
        i.get_category_display(),
        url=_master_url("items", i),
        status=_inactive(i),
    )


def _kinds() -> list[Kind]:
    # Imported here: core is loaded before the business apps.
    from apps.inventory import receipts as grns
    from apps.inventory.models import Item
    from apps.masters.models import Customer, Supplier
    from apps.payments import services as payments
    from apps.production import jobs
    from apps.production import orders as production_orders
    from apps.purchasing import invoices as supplier_invoices
    from apps.purchasing import orders as purchase_orders
    from apps.purchasing import requests as purchase_requests
    from apps.purchasing import returns as supplier_returns
    from apps.sales import (
        advances,
        credit_notes,
        deliveries,
        invoices,
        proformas,
        receipts,
    )
    from apps.sales import orders as sales_orders
    from apps.sales import services as quotations
    from apps.vouchers import services as vouchers

    cust = ("customer__name", "customer__code")
    supp = ("supplier__name", "supplier__code")
    return [
        Kind(
            "customers",
            ("sales",),
            lambda u: Customer.objects.all(),
            ("name", "code", "phone", "email", "vat_no", "tin"),
            _customer,
        ),
        Kind(
            "suppliers",
            ("payees",),
            lambda u: Supplier.objects.all(),
            ("name", "code", "phone", "email", "contact_person", "vat_no", "tin"),
            _supplier,
        ),
        Kind(
            "items",
            ("stores",),
            lambda u: Item.objects.all(),
            ("code", "name", "description"),
            _item,
        ),
        Kind(
            "quotations",
            ("sales",),
            lambda u: quotations.visible(u).select_related("customer"),
            ("number", *cust, "enquiry_ref", "lines__description", "lines__drawing_no"),
            lambda q: _row(q, q.number, _party(q.customer), q.quote_date, f"/quotations/{q.pk}"),
            many=True,
        ),
        Kind(
            "proformas",
            ("sales",),
            lambda u: proformas.visible(u).select_related("customer"),
            ("number", *cust, "customer_po"),
            lambda p: _row(p, p.number, _party(p.customer), p.issue_date, f"/proformas/{p.pk}"),
        ),
        Kind(
            "sales_orders",
            ("sales",),
            lambda u: sales_orders.visible(u).select_related("customer"),
            ("number", *cust, "customer_po", "lines__description", "lines__drawing_no"),
            lambda o: _row(
                o,
                o.number,
                _party(o.customer) + (f" · PO {o.customer_po}" if o.customer_po else ""),
                o.order_date,
                f"/sales-orders/{o.pk}",
            ),
            many=True,
        ),
        Kind(
            "delivery_notes",
            ("sales", "stores"),
            lambda u: deliveries.visible(u).select_related("order__customer"),
            (
                "number",
                "order__number",
                "order__customer__name",
                "order__customer__code",
                "vehicle_no",
            ),
            lambda d: _row(
                d,
                d.number,
                f"{_party(d.order.customer)} · {d.order.number}",
                d.delivery_date,
                f"/delivery-notes/{d.pk}",
            ),
        ),
        Kind(
            "tax_invoices",
            ("sales", "accounting"),
            lambda u: invoices.visible(u).select_related("customer"),
            ("number", "customer_name", *cust, "customer_po", "order__number"),
            lambda i: _row(
                i,
                i.number,
                i.customer_name or _party(i.customer),
                i.invoice_date,
                f"/tax-invoices/{i.pk}",
                status=receipts.payment_label(i),
            ),
        ),
        Kind(
            "credit_notes",
            ("sales", "accounting"),
            lambda u: credit_notes.visible(u).select_related("customer", "invoice"),
            ("number", *cust, "invoice__number"),
            lambda c: _row(
                c,
                c.number,
                f"{_party(c.customer)} · {c.invoice.number}",
                c.credit_date,
                f"/credit-notes/{c.pk}",
            ),
        ),
        Kind(
            "receipts",
            ("payments",),
            lambda u: receipts.visible(u).select_related("customer"),
            ("number", *cust, "reference"),
            lambda r: _row(r, r.number, _party(r.customer), r.receipt_date, f"/receipts/{r.pk}"),
        ),
        Kind(
            "advances",
            ("payments",),
            lambda u: advances.visible(u).select_related("customer"),
            ("number", *cust, "reference"),
            lambda a: _row(a, a.number, _party(a.customer), a.receipt_date, f"/advances/{a.pk}"),
        ),
        Kind(
            "purchase_requests",
            ("purchasing", "stores"),
            lambda u: purchase_requests.visible(u).select_related("supplier"),
            ("number", *supp),
            lambda r: _row(
                r, r.number, _party(r.supplier), r.needed_by, f"/purchase-requests/{r.pk}"
            ),
        ),
        Kind(
            "purchase_orders",
            ("purchasing",),
            lambda u: purchase_orders.visible(u).select_related("supplier"),
            ("number", *supp),
            lambda o: _row(o, o.number, _party(o.supplier), o.po_date, f"/purchase-orders/{o.pk}"),
        ),
        Kind(
            "goods_receipts",
            ("stores",),
            lambda u: grns.visible(u).select_related("supplier"),
            (
                "number",
                *supp,
                "delivery_note_no",
                "supplier_invoice_no",
                "purchase_order__number",
                "vehicle_no",
            ),
            lambda g: _row(
                g, g.number, _party(g.supplier), g.receipt_date, f"/goods-receipts/{g.pk}"
            ),
        ),
        Kind(
            "supplier_invoices",
            ("vouchers",),
            lambda u: supplier_invoices.visible(u),
            ("number", "invoice_no", *supp),
            lambda i: _row(
                i,
                f"{i.number} · {i.invoice_no}",
                _party(i.supplier),
                i.invoice_date,
                f"/supplier-invoices/{i.pk}",
            ),
            extra_check=lambda u: not kept_from_money(u),
        ),
        Kind(
            "supplier_returns",
            ("stores",),
            lambda u: supplier_returns.visible(u).select_related("supplier"),
            ("number", *supp),
            lambda r: _row(
                r, r.number, _party(r.supplier), r.return_date, f"/supplier-returns/{r.pk}"
            ),
        ),
        Kind(
            "vouchers",
            ("vouchers",),
            lambda u: vouchers.visible(u).select_related("payee"),
            ("number", "payee__name", "payee__code", "description", "lines__invoice_no"),
            lambda v: _row(
                v,
                v.number,
                v.payee.name if v.payee else v.description,
                v.voucher_date,
                f"/vouchers/{v.pk}",
            ),
            many=True,
        ),
        Kind(
            "payments",
            ("payments",),
            lambda u: payments.visible(u).select_related("voucher", "voucher__payee"),
            ("number", "reference", "voucher__number", "voucher__payee__name"),
            lambda p: _row(
                p,
                p.number,
                " · ".join(
                    x
                    for x in (p.voucher.payee.name if p.voucher.payee else "", p.voucher.number)
                    if x
                ),
                p.payment_date,
                f"/payments?from={p.payment_date}&to={p.payment_date}",
                status="Cancelled" if p.cancelled else "",
            ),
        ),
        Kind(
            "production_orders",
            ("production_planning", "stores"),
            lambda u: production_orders.visible(u).select_related("item"),
            ("number", "item__code", "item__name", "sales_line__order__number"),
            lambda o: _row(
                o,
                o.number,
                f"{o.item.code} {o.item.name}",
                timezone.localdate(o.created_at),
                f"/production-orders?order={o.pk}",
            ),
        ),
        Kind(
            "job_orders",
            ("production_planning", "stores"),
            lambda u: jobs.visible(u),
            ("number", "description", "drawing_no", "item__code", "sales_line__order__number"),
            lambda j: _row(j, j.number, j.description, j.due_date, f"/job-orders?job={j.pk}"),
        ),
    ]


def kinds_for(user: User) -> list[Kind]:
    return [kind for kind in _kinds() if kind.allowed(user)]


def search(user: User, text: str, only: str = "") -> dict:
    """The first few matches of each kind the user may see, newest first.

    `only` limits the search to one kind (to see more of it). Kinds with no match are left
    out. Too short a text finds nothing, so one letter does not search everything.
    """
    text = (text or "").strip()
    terms = _terms(text)
    if len(text) < MIN_LENGTH or not terms:
        return {"query": text, "groups": []}
    limit = PER_KIND * 4 if only else PER_KIND
    groups = []
    for kind in kinds_for(user):
        if only and kind.key != only:
            continue
        rows = _matching(kind.rows(user), kind.fields, terms)
        if kind.many:
            rows = rows.distinct()
        found = list(rows.order_by("-pk")[: limit + 1])
        if not found:
            continue
        groups.append(
            {
                "key": kind.key,
                "results": [kind.show(obj) for obj in found[:limit]],
                "more": len(found) > limit,
            }
        )
    return {"query": text, "groups": groups}
