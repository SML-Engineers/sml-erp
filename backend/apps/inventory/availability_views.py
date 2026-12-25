"""Stock free to promise (owner, 25 Dec 2026): per item and division, what is in stock,
promised, coming and free; and for one item the dated events behind it, with the date from
which a quantity is free. Quantities only, no values. For Sales, the stores, purchasing and
production planning, in the user's divisions."""

from decimal import Decimal, InvalidOperation

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import exports
from apps.core.access import division_scope, has_access
from apps.core.permissions import AreaAccess, IsFullyAuthenticated

from . import availability
from .models import Item

AREAS = ("sales", "stores", "purchasing", "production_planning")


class CanSeeAvailability(AreaAccess):
    """View access to any one of Sales, the stores, purchasing or production planning."""

    def has_permission(self, request, view):
        if not IsFullyAuthenticated.has_permission(self, request, view):
            return False
        return any(has_access(request.user, area, "view") for area in AREAS)


def _q(value: Decimal) -> str:
    return f"{value.normalize():f}" if value else "0"


def _divisions(request):
    scope = division_scope(request.user)
    code = (request.query_params.get("division") or "").strip().upper()
    return scope.filter(code=code) if code else scope


def _figures(f: availability.Figures) -> dict:
    return {
        "in_stock": _q(f.in_stock),
        "waiting_qc": _q(f.waiting_qc),
        "rejected": _q(f.rejected),
        "on_order": _q(f.on_order),
        "requested": _q(f.requested),
        "being_made": _q(f.being_made),
        "coming": _q(f.coming),
        "for_production": _q(f.for_production),
        "for_sales": _q(f.for_sales),
        "promised": _q(f.promised),
        "free_now": _q(f.free_now),
        "free": _q(f.free),
    }


class AvailabilityListView(APIView):
    permission_classes = [CanSeeAvailability]
    access_area = "sales"  # or any of AREAS

    def get(self, request):
        params = request.query_params
        divisions = {d.pk: d for d in _divisions(request)}
        found = availability.figures(divisions=divisions.keys()) if divisions else {}
        items = Item.objects.in_bulk({i for i, _ in found})
        q = (params.get("q") or "").strip().lower()
        category = params.get("category") or ""
        short = params.get("short") in ("1", "true")
        rows = []
        for (item_id, division_id), f in found.items():
            item = items[item_id]
            if q and q not in item.code.lower() and q not in item.name.lower():
                continue
            if category and item.category != category:
                continue
            if short and f.free >= 0 and f.free_now >= 0:
                continue
            rows.append(
                {
                    "item": {
                        "id": item.pk,
                        "code": item.code,
                        "name": item.name,
                        "unit": item.unit,
                        "category": item.category,
                    },
                    "division": divisions[division_id].code,
                    **_figures(f),
                }
            )
        rows.sort(key=lambda r: (r["item"]["code"], r["division"]))
        fmt = (params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            return self._export(request, fmt, rows)
        return Response({"rows": rows})

    def _export(self, request, fmt, rows):
        flat = [
            {
                "item": f"{r['item']['code']} {r['item']['name']}",
                "division": r["division"],
                "unit": r["item"]["unit"],
                **{k: Decimal(r[k]) for k in NUMBERS},
            }
            for r in rows
        ]
        columns = [
            exports.Column("item", "Item", width=2.2),
            exports.Column("division", "Division", width=0.6),
            exports.Column("unit", "Unit", width=0.5),
            *[exports.Column(k, label, "number", width=0.8) for k, label in NUMBERS.items()],
        ]
        return exports.response(
            fmt,
            title="Stock free to promise",
            subtitle=f"As at {timezone.localtime():%d/%m/%Y %H:%M}",
            columns=columns,
            rows=flat,
            filename="stock-free-to-promise",
            user=request.user,
        )


NUMBERS = {
    "in_stock": "In stock",
    "waiting_qc": "Waiting for QC",
    "on_order": "On order",
    "requested": "Requested",
    "being_made": "Being made",
    "for_production": "Promised to production",
    "for_sales": "Promised to sales",
    "free_now": "Free now",
    "free": "Free with what is coming",
}


class AvailabilityDetailView(APIView):
    permission_classes = [CanSeeAvailability]
    access_area = "sales"  # or any of AREAS

    def get(self, request, pk: int, division: str):
        item = get_object_or_404(Item, pk=pk)
        found = get_object_or_404(division_scope(request.user), code=division.upper())
        figures, events = availability.timeline(item, found)
        balance = Decimal("0")
        out = []
        for e in events:
            balance += e.quantity
            out.append(
                {
                    "date": e.day.isoformat() if e.day else None,
                    "kind": e.kind,
                    "quantity": _q(e.quantity),
                    "document": e.document,
                    "link": e.link,
                    "note": e.note,
                    "balance": _q(balance),
                }
            )
        answer = None
        wanted = (request.query_params.get("quantity") or "").strip()
        if wanted:
            try:
                quantity = Decimal(wanted)
            except InvalidOperation:
                quantity = None
            if quantity is not None and quantity > 0:
                when = availability.promise_date(events, quantity)
                answer = {
                    "quantity": _q(quantity),
                    "possible": when is not False,
                    "date": when.isoformat() if when else None,
                }
        return Response(
            {
                "item": {
                    "id": item.pk,
                    "code": item.code,
                    "name": item.name,
                    "unit": item.unit,
                    "category": item.category,
                },
                "division": found.code,
                "today": timezone.localdate().isoformat(),
                "figures": _figures(figures),
                "events": out,
                "promise": answer,
            }
        )
