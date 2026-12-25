"""Contact lists (owner, 25 Dec 2026, from the QuickBooks lists): suppliers and payees, and
customers, with their phone, email, contact person, address and tax numbers, to print or
download. Suppliers need Payees: View; customers need Sales: View. Active ones only unless
?include_inactive=1. Bank details are never listed here."""

from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import exports
from apps.core.exports import Column
from apps.core.permissions import AreaAccess

from .models import Customer, Supplier


def _answer(request, title, columns, rows, filename):
    fmt = (request.query_params.get("export") or "").lower()
    if fmt in exports.FORMATS:
        return exports.response(
            fmt,
            title=title,
            subtitle="Active only"
            if request.query_params.get("include_inactive") not in ("1", "true")
            else "Active and inactive",
            columns=columns,
            rows=rows,
            filename=filename,
            user=request.user,
            totals=False,
        )
    return Response({"rows": rows})


def _active(request, rows):
    if request.query_params.get("include_inactive") not in ("1", "true"):
        rows = rows.filter(is_active=True)
    return rows.order_by("name")


class SupplierContactsView(APIView):
    permission_classes = [AreaAccess]
    access_area = "payees"
    access_write_level = "view"

    def get(self, request):
        rows = [
            {
                "code": s.code,
                "name": s.name,
                "category": s.get_category_display(),
                "contact_person": s.contact_person,
                "contact_phone": s.contact_phone,
                "phone": s.phone,
                "email": s.email,
                "address": " ".join(s.address.split()),
                "vat_no": s.vat_no,
                "tin": s.tin,
                "terms": s.payment_terms_days,
                "active": "Yes" if s.is_active else "No",
            }
            for s in _active(request, Supplier.objects.all())[:5000]
        ]
        return _answer(
            request,
            "Supplier contact list",
            [
                Column("code", "Code", width=0.7),
                Column("name", "Supplier", width=1.8),
                Column("contact_person", "Contact", width=1.2),
                Column("contact_phone", "Contact phone"),
                Column("phone", "Phone"),
                Column("email", "Email", width=1.6),
                Column("address", "Address", width=2.2),
                Column("vat_no", "VAT no."),
                Column("terms", "Terms (days)", "number", width=0.6),
            ],
            rows,
            "supplier-contacts",
        )


class CustomerContactsView(APIView):
    permission_classes = [AreaAccess]
    access_area = "sales"
    access_write_level = "view"

    def get(self, request):
        rows = [
            {
                "code": c.code,
                "name": c.name,
                "phone": c.phone,
                "email": c.email,
                "billing_address": " ".join(c.billing_address.split()),
                "delivery_address": " ".join(c.delivery_address.split()),
                "vat_no": c.vat_no,
                "tin": c.tin,
                "terms": c.payment_terms_days,
                "active": "Yes" if c.is_active else "No",
            }
            for c in _active(request, Customer.objects.all())[:5000]
        ]
        return _answer(
            request,
            "Customer contact list",
            [
                Column("code", "Code", width=0.7),
                Column("name", "Customer", width=1.8),
                Column("phone", "Phone"),
                Column("email", "Email", width=1.6),
                Column("billing_address", "Billing address", width=2.2),
                Column("delivery_address", "Delivery address", width=2.2),
                Column("vat_no", "VAT no."),
                Column("terms", "Terms (days)", "number", width=0.6),
            ],
            rows,
            "customer-contacts",
        )
