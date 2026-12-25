"""The panels behind the detail arrows (owner, 25 Dec 2026). Read only. Each panel checks
the user's rights itself, in details.py, so a panel a person may not see is refused here even
if the page showed the arrow."""

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsFullyAuthenticated
from apps.inventory.models import Item
from apps.masters.models import Customer, Supplier

from . import details
from .models import Account

PANELS = {
    "customer": (Customer, details.customer),
    "customer-balance": (Customer, details.customer_open_invoices),
    "supplier": (Supplier, details.supplier),
    "supplier-balance": (Supplier, details.supplier_open_bills),
    "item": (Item, details.item),
    "account": (Account, details.account),
}


class DetailView(APIView):
    """GET /details/<kind>/<id>/, or /details/item/code/<code>/ where a page knows only the
    item's code."""

    permission_classes = [IsFullyAuthenticated]

    def get(self, request, kind, pk=None, code=None):
        model, build = PANELS[kind]
        lookup = {"pk": pk} if pk is not None else {"code": code}
        try:
            # Refuse before looking the record up, so a refusal says nothing about what exists.
            build_for = _checked(request.user, kind)
            return Response(build_for(request.user, get_object_or_404(model, **lookup)))
        except details.NotAllowed as error:
            raise PermissionDenied(str(error)) from error


def _checked(user, kind):
    if not details.ALLOWED[kind](user):
        raise details.NotAllowed("You do not have access to these details.")
    return PANELS[kind][1]
