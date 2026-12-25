"""Stock on hand and stock movements (P16-09). Balances are worked out from the movements;
Stores: View, for the user's divisions."""

from decimal import Decimal

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import exports
from apps.core.access import division_scope
from apps.core.permissions import AreaAccess

from . import inspections, stock
from .models import Item, StockMovement, Store


class _Stock(APIView):
    permission_classes = [AreaAccess]
    access_area = "stores"


def _sees_values(user) -> bool:
    """Owner, 12 Nov 2026: stock values (average cost, value, total) are for the people who may
    see costs (Director, Accountant, Auditor, cost viewers); others see quantities only."""
    from apps.production import costs

    return costs.can_see(user)


def _movements(request):
    rows = StockMovement.objects.filter(division__in=division_scope(request.user))
    params = request.query_params
    if params.get("division"):
        rows = rows.filter(division__code=params["division"].upper())
    if params.get("item"):
        rows = rows.filter(item_id=params["item"])
    if params.get("store"):
        rows = rows.filter(store_id=params["store"])
    if params.get("lot"):
        rows = rows.filter(lot_no=params["lot"].strip())
    # Stock on a past date (owner, 25 Dec 2026, SAP MB5B): the movements up to that day.
    as_at = _as_at(request)
    if as_at is not None:
        rows = rows.filter(movement_date__lte=as_at)
    return rows


def _as_at(request):
    from datetime import date

    value = request.query_params.get("as_at") or ""
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


class StockOnHandView(_Stock):
    def get(self, request):
        rows = _movements(request)
        sees = _sees_values(request.user)
        by_lot = request.query_params.get("lots") in ("1", "true")
        found = stock.balances(rows, by_lot=by_lot)
        averages = stock.average_costs(rows)
        items = Item.objects.in_bulk({r["item"] for r in found})
        stores = Store.objects.select_related("division").in_bulk({r["store"] for r in found})
        total = sum((r["value"] for r in found), Decimal("0"))
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            rows = [
                {
                    "item": f"{items[r['item']].code} {items[r['item']].name}",
                    "store": stores[r["store"]].code,
                    "lot": r.get("lot_no") or "",
                    "quantity": f"{r['quantity'].normalize():f}",
                    "unit": items[r["item"]].unit,
                    "average_cost": f"{averages[r['item']]:,.2f}"
                    if stores[r["store"]].kind == Store.Kind.MAIN and r["item"] in averages
                    else "",
                    "value": r["value"],
                }
                for r in found
            ]
            columns = [
                exports.Column("item", "Item", width=2.2),
                exports.Column("store", "Store", width=0.8),
                *([exports.Column("lot", "Lot", width=1.4)] if by_lot else []),
                exports.Column("quantity", "Quantity", "number", width=0.8),
                exports.Column("unit", "Unit", width=0.5),
            ]
            if sees:
                columns += [
                    exports.Column("average_cost", "Average cost (LKR)", "number", width=0.9),
                    exports.Column("value", "Value (LKR)", "money"),
                ]
            return exports.response(
                fmt,
                title="Stock on hand",
                subtitle=(
                    f"At the end of {_as_at(request):%d/%m/%Y}"
                    if _as_at(request)
                    else f"As at {timezone.localtime():%d/%m/%Y %H:%M}"
                )
                + (" by lot" if by_lot else ""),
                columns=columns,
                rows=rows,
                filename="stock-on-hand",
                user=request.user,
            )
        flagged = inspections.deviation_lots([r.get("lot_no") for r in found]) if by_lot else {}
        return Response(
            {
                "sees_values": sees,
                "total_value": str(total) if sees else None,
                "rows": [
                    {
                        "item": {
                            "id": r["item"],
                            "code": items[r["item"]].code,
                            "name": items[r["item"]].name,
                            "unit": items[r["item"]].unit,
                        },
                        "store": {
                            "id": r["store"],
                            "code": stores[r["store"]].code,
                            "kind": stores[r["store"]].kind,
                            "division": stores[r["store"]].division.code,
                        },
                        "lot_no": r.get("lot_no"),
                        "deviation": inspections.deviation_note(r.get("lot_no") or "", flagged),
                        "quantity": str(r["quantity"]),
                        "value": str(r["value"]) if sees else None,
                        "average_cost": None
                        if not sees or stores[r["store"]].kind != Store.Kind.MAIN
                        else str(averages.get(r["item"], "")) or None,
                    }
                    for r in found
                ],
            }
        )


def _issue(m) -> dict | None:
    """The stores issue or return a movement came from, and where it went (T33)."""
    if m.issue_line_id is None:
        return None
    issue = m.issue_line.issue
    to = issue.division.code + (f" · {issue.section.name}" if issue.section_id else "")
    return {"number": issue.number, "to": to}


class MovementListView(_Stock):
    def get(self, request):
        rows = (
            _movements(request)
            .select_related(
                "item",
                "store",
                "receipt_line__receipt",
                "opening_line__opening",
                "issue_line__issue__division",
                "issue_line__issue__section",
                "adjustment_line__adjustment",
                "journal_entry",
                "created_by",
            )
            .order_by("-movement_date", "-id")[:2000]
        )
        sees = _sees_values(request.user)
        return Response(
            [
                {
                    "id": m.id,
                    "date": m.movement_date,
                    "kind": m.kind,
                    # Testing T33 (21 Nov 2026): the name, so a page never shows a raw key.
                    "kind_label": m.get_kind_display(),
                    "item": {"id": m.item_id, "code": m.item.code, "unit": m.item.unit},
                    "store": m.store.code,
                    "lot_no": m.lot_no,
                    "quantity": str(m.quantity),
                    "value": str(m.value) if sees else None,
                    "grn": None
                    if m.receipt_line_id is None
                    else {"id": m.receipt_line.receipt_id, "number": m.receipt_line.receipt.number},
                    "opening": None
                    if m.opening_line_id is None
                    else {
                        "id": m.opening_line.opening_id,
                        "number": m.opening_line.opening.number,
                    },
                    "issue": _issue(m),
                    "adjustment": None
                    if m.adjustment_line_id is None
                    else m.adjustment_line.adjustment.number,
                    "journal": None if m.journal_entry_id is None else m.journal_entry.number,
                    "by": m.created_by.full_name,
                }
                for m in rows
            ]
        )


class InventoryStatusView(_Stock):
    """Inventory status (owner, 25 Dec 2026): on hand, on order and available per item, with
    the last supplier; ?by=supplier groups by that supplier; ?export=xlsx|pdf."""

    def get(self, request):
        from .status_report import inventory_status, supplier_totals

        sees = _sees_values(request.user)
        by_supplier = request.query_params.get("by") == "supplier"
        rows = inventory_status(request.user, sees_values=sees, by_supplier=by_supplier)
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            columns = [
                *([exports.Column("supplier", "Last supplier", width=1.6)] if by_supplier else []),
                exports.Column("code", "Code", width=0.8),
                exports.Column("name", "Item", width=2),
                exports.Column("unit", "Unit", width=0.5),
                exports.Column("on_hand", "On hand", "number", width=0.8),
                exports.Column("on_order", "On order", "number", width=0.8),
                exports.Column("available", "On hand + on order", "number", width=0.9),
                *([] if by_supplier else [exports.Column("supplier", "Last supplier", width=1.6)]),
                exports.Column("last_price", "Last price", width=1),
                *([exports.Column("value", "Value (LKR)", "money")] if sees else []),
            ]
            return exports.response(
                fmt,
                title="Inventory status" + (" by supplier" if by_supplier else ""),
                subtitle=f"At {timezone.localdate():%d/%m/%Y}; on order = still to come on "
                "approved purchase orders",
                columns=columns,
                rows=rows,
                filename="inventory-status",
                user=request.user,
                totals=sees,
            )
        return Response(
            {
                "rows": rows,
                "sees_values": sees,
                "suppliers": supplier_totals(rows) if by_supplier else [],
            }
        )
