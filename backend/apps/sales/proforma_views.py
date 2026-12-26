"""Proforma invoices API (P15-08). Rules live in proformas.py; every endpoint checks Sales
access and returns only proformas the user may see."""

from decimal import Decimal

from django.db.models import Exists, OuterRef
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import print_templates
from apps.core.permissions import AreaAccess
from apps.masters.models import CompanyAccount

from . import orders, proforma_email, proforma_printing, proformas, services
from .document_pdf import screen_taxes
from .models import ProformaInvoice, QuotationLine, SalesOrder, SalesOrderLine
from .services import SalesError
from .services import visible as visible_quotations


class _Sales(APIView):
    permission_classes = [AreaAccess]
    access_area = "sales"
    access_write_level = "enter"


def _error(error):
    return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)


def _get(user, pk) -> ProformaInvoice:
    return get_object_or_404(proformas.visible(user), pk=pk)


def _text(value):
    return None if value is None else str(value)


def _summary(p: ProformaInvoice) -> dict:
    return {
        "id": p.id,
        "number": p.number,
        "issue_date": p.issue_date,
        "status": p.status,
        "division": p.division.code,
        "customer": {"id": p.customer_id, "code": p.customer.code, "name": p.customer.name},
        "quotation": None
        if p.quotation_id is None
        else {"id": p.quotation_id, "label": p.quotation.label},
        # Made from a sales order instead (owner, 26 Dec 2026).
        "sales_order": None
        if p.sales_order_id is None
        else {"id": p.sales_order_id, "number": p.sales_order.number},
        "currency": p.currency.code,
        "total_amount": str(p.total_amount),
        "total_lkr": str(p.total_lkr),
        "created_by": p.created_by.full_name,
        # Clear statuses (owner, 16 Nov 2026): "Cancelled by Dilini", "Issued, order made".
        "cancelled_by": p.cancelled_by.full_name if p.cancelled_by_id else None,
        "ordered": _ordered(p),
    }


def _ordered(p: ProformaInvoice) -> bool:
    """Whether a sales order (not cancelled) was made from it."""
    known = getattr(p, "has_order", None)
    if known is not None:
        return known
    return p.sales_orders.exclude(status=SalesOrder.Status.CANCELLED).exists()


def _detail(p: ProformaInvoice, user) -> dict:
    body = _summary(p)
    totals = proformas.packing_totals(p)
    body |= {
        "contact": None if p.contact is None else {"id": p.contact_id, "name": p.contact.name},
        "exchange_rate": str(p.exchange_rate),
        "rate_date": p.rate_date,
        "customer_po": p.customer_po,
        "payment_terms": p.payment_terms,
        "delivery_lead_time": p.delivery_lead_time,
        "incoterm": p.incoterm,
        "port_of_loading": p.port_of_loading,
        "port_of_destination": p.port_of_destination,
        "bank_account": None
        if p.bank_account is None
        else {"id": p.bank_account_id, "code": p.bank_account.code, "name": p.bank_account.name},
        "advance_pct": str(p.advance_pct),
        "advance_amount": str(p.advance_amount),
        "advance_before_vat": p.advance_before_vat,
        "notes": p.notes,
        "discount_pct": str(p.discount_pct),
        "discount_total": str(p.discount_total),
        "subtotal": str(p.subtotal),
        "tax_total": str(p.tax_total),
        "lines_total": str(sum((line.amount for line in p.lines.all()), Decimal("0"))),
        **screen_taxes(
            p.lines.select_related("tax_code"),
            p.issue_date,
            p.subtotal,
            inside=p.sscl_in_price,
            discount_pct=p.discount_pct,
        ),
        "cancel_reason": p.cancel_reason,
        "cancelled_by": p.cancelled_by.full_name if p.cancelled_by_id else None,
        "cancelled_at": p.cancelled_at,
        "lines": [
            {
                "line_no": line.line_no,
                # The line it was made from: a quotation line, or on a proforma made from a
                # sales order, the order's line (see "quotation_lines").
                "quotation_line": line.order_line_id
                if p.sales_order_id
                else line.quotation_line_id,
                "description": line.description,
                "drawing_no": line.drawing_no,
                "drawing_rev": line.drawing_rev,
                "quantity": str(line.quantity),
                "unit": line.unit,
                "unit_price": str(line.unit_price),
                "is_tooling": line.is_tooling,
                "amount": str(line.amount),
                "discount": str(line.discount),
                "tax_amount": str(line.tax_amount),
                "total": str(line.total),
                **{
                    name: _text(getattr(line, name))
                    for name in (
                        "cartons",
                        "qty_per_carton",
                        "net_weight_kg",
                        "gross_weight_kg",
                        "carton_length_cm",
                        "carton_width_cm",
                        "carton_height_cm",
                    )
                },
                "volume_m3": _text(proformas.volume_m3(line)),
            }
            for line in p.lines.all()
        ],
        "packing_totals": {key: _text(value) for key, value in totals.items()},
        # The lines it can be made of, with their prices and breaks: the quotation's, or on a
        # proforma made from a sales order, the order's (at the order's price, no breaks).
        "quotation_lines": _order_lines(p)
        if p.sales_order_id
        else [
            {
                "id": line.id,
                "line_no": line.line_no,
                "description": line.description,
                "quantity": str(line.quantity),
                "unit_price": str(line.unit_price),
                "breaks": [
                    {"quantity": str(b.quantity), "unit_price": str(b.unit_price)}
                    for b in line.breaks.all()
                ],
            }
            for line in p.quotation.lines.filter(set_line__isnull=True).prefetch_related("breaks")
        ],
        "can_edit": proformas.can_edit(user, p),
        # The company's bank accounts the customer may be asked to pay into (draft only).
        "bank_choices": [
            {
                "id": a.id,
                "code": a.code,
                "name": a.name,
                "bank_name": a.bank_name,
                "currency": a.currency.code,
            }
            for a in CompanyAccount.objects.filter(
                is_active=True, kind__in=proformas.BANK_KINDS
            ).select_related("currency")
        ]
        if proformas.can_edit(user, p)
        else [],
        "can_cancel": proformas.can_cancel(user, p),
        "can_email": proformas.can_email(user, p),
        "emails": proforma_email.history(p),
        "advances": [
            {"id": a.id, "number": a.number, "status": a.status, "amount": str(a.amount)}
            for a in p.advances.all()
        ],
        "sales_orders": [
            {"id": o.id, "number": o.number, "status": o.status}
            for o in orders.visible(user).filter(proforma=p)
        ],
        # Every order of its quotation, not cancelled: making one more is asked for first
        # (Round 1 retest, 14 Dec 2026).
        "quotation_sales_orders": [
            o.number
            for o in orders.visible(user)
            .filter(quotation_id=p.quotation_id)
            .exclude(status=SalesOrder.Status.CANCELLED)
            .order_by("number")
        ]
        if p.quotation_id
        else [],
        # A proforma made from a sales order already has its order.
        "can_make_sales_order": p.status == ProformaInvoice.Status.ISSUED
        and p.sales_order_id is None
        and services.can_enter(user)
        and p.created_by_id == user.pk,
    }
    return body


def _order_lines(p: ProformaInvoice) -> list[dict]:
    return [
        {
            "id": line.id,
            "line_no": line.line_no,
            "description": line.description,
            "quantity": str(line.quantity),
            "unit_price": str(line.unit_price),
            "breaks": [],
        }
        for line in p.sales_order.lines.all()
    ]


class PackingFields(serializers.Serializer):
    quotation_line = serializers.IntegerField()
    quantity = serializers.CharField(max_length=30)
    cartons = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True
    )
    qty_per_carton = serializers.CharField(
        max_length=30, required=False, allow_blank=True, allow_null=True
    )
    net_weight_kg = serializers.CharField(
        max_length=30, required=False, allow_blank=True, allow_null=True
    )
    gross_weight_kg = serializers.CharField(
        max_length=30, required=False, allow_blank=True, allow_null=True
    )
    carton_length_cm = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True
    )
    carton_width_cm = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True
    )
    carton_height_cm = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True
    )


class ProformaInput(serializers.Serializer):
    customer_po = serializers.CharField(max_length=50, required=False, allow_blank=True)
    payment_terms = serializers.CharField(max_length=200, required=False, allow_blank=True)
    delivery_lead_time = serializers.CharField(max_length=100, required=False, allow_blank=True)
    incoterm = serializers.CharField(max_length=3, required=False, allow_blank=True)
    port_of_loading = serializers.CharField(max_length=100, required=False, allow_blank=True)
    port_of_destination = serializers.CharField(max_length=100, required=False, allow_blank=True)
    bank_account = serializers.IntegerField(required=False, allow_null=True)
    advance_pct = serializers.CharField(
        max_length=10, required=False, allow_blank=True, allow_null=True
    )
    discount_pct = serializers.CharField(
        max_length=10, required=False, allow_blank=True, allow_null=True
    )
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = PackingFields(many=True)


class ProformaListView(_Sales):
    def get(self, request):
        rows = (
            proformas.visible(request.user)
            .select_related("division", "customer", "quotation", "sales_order", "currency")
            .select_related("created_by")
            .select_related("cancelled_by")
            .annotate(
                has_order=Exists(
                    SalesOrder.objects.filter(proforma=OuterRef("pk")).exclude(
                        status=SalesOrder.Status.CANCELLED
                    )
                )
            )
        )
        if request.query_params.get("status"):
            rows = rows.filter(status__in=request.query_params["status"].split(","))
        if request.query_params.get("quotation"):
            rows = rows.filter(quotation_id=request.query_params["quotation"])
        if request.query_params.get("sales_order"):
            rows = rows.filter(sales_order_id=request.query_params["sales_order"])
        return Response([_summary(p) for p in rows[:2000]])

    def post(self, request):
        again = request.data.get("again") is True
        if request.data.get("sales_order") is not None:
            # The whole sales order, at any time (owner, 26 Dec 2026).
            order = orders.visible(request.user).filter(pk=request.data["sales_order"]).first()
            if order is None:
                return _error("Choose one of your sales orders.")
            try:
                made = proformas.from_order(request.user, order, again=again)
            except SalesError as error:
                return _error(error)
            return Response(_detail(made, request.user), status=status.HTTP_201_CREATED)
        quotation_id = request.data.get("quotation")
        quotation = visible_quotations(request.user).filter(pk=quotation_id).first()
        if quotation is None:
            return _error("Choose one of your accepted quotations.")
        try:
            made = proformas.create(request.user, quotation, again=again)
        except SalesError as error:
            return _error(error)
        return Response(_detail(made, request.user), status=status.HTTP_201_CREATED)


class ProformaDetailView(_Sales):
    def get(self, request, pk):
        return Response(_detail(_get(request.user, pk), request.user))

    def put(self, request, pk):
        proforma = _get(request.user, pk)
        data = ProformaInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        lines = []
        for row in values.pop("lines"):
            pk_ = row.pop("quotation_line")
            if proforma.sales_order_id:  # the id is the order's line (see _detail)
                ordered = SalesOrderLine.objects.filter(pk=pk_).first()
                lines.append(proformas.LineInput(None, order_line=ordered, **row))
            else:
                source = QuotationLine.objects.filter(pk=pk_).first()
                lines.append(proformas.LineInput(quotation_line=source, **row))
        if "bank_account" in values:
            pk_ = values["bank_account"]
            values["bank_account"] = (
                None if pk_ is None else CompanyAccount.objects.filter(pk=pk_).first() or "unknown"
            )
        try:
            proforma = proformas.save(request.user, proforma, lines=lines, **values)
        except SalesError as error:
            return _error(error)
        return Response(_detail(ProformaInvoice.objects.get(pk=proforma.pk), request.user))


class ProformaIssueView(_Sales):
    def post(self, request, pk):
        proforma = _get(request.user, pk)
        try:
            proforma = proformas.issue(request.user, proforma)
        except SalesError as error:
            return _error(error)
        return Response(_detail(proforma, request.user))


class ProformaCancelView(_Sales):
    # The creator (Sales: Enter) or the Sales Manager (Sales: Approve); the service decides.
    access_write_level = "view"

    def post(self, request, pk):
        proforma = _get(request.user, pk)
        try:
            proforma = proformas.cancel(request.user, proforma, str(request.data.get("reason", "")))
        except SalesError as error:
            return _error(error)
        return Response(_detail(proforma, request.user))


class ProformaPdfView(_Sales):
    def get(self, request, pk):
        proforma = _get(request.user, pk)
        with print_templates.choosing(request.query_params.get("template")):
            pdf = proforma_printing.render(proforma)
        response = HttpResponse(pdf, content_type="application/pdf")
        disposition = "attachment" if request.query_params.get("download") else "inline"
        response["Content-Disposition"] = (
            f'{disposition}; filename="Proforma-{proforma.number}.pdf"'
        )
        return response


class EmailInput(serializers.Serializer):
    to = serializers.ListField(child=serializers.CharField(max_length=254), max_length=20)
    cc = serializers.ListField(
        child=serializers.CharField(max_length=254), max_length=20, required=False
    )
    subject = serializers.CharField(max_length=200)
    body = serializers.CharField(max_length=20000)


class ProformaEmailView(_Sales):
    access_write_level = "view"

    def get(self, request, pk):
        proforma = _get(request.user, pk)
        try:
            return Response(proforma_email.draft(request.user, proforma))
        except SalesError as error:
            return _error(error)

    def post(self, request, pk):
        proforma = _get(request.user, pk)
        data = EmailInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        try:
            record = proforma_email.send(
                request.user,
                proforma,
                to=values["to"],
                cc=values.get("cc", []),
                subject=values["subject"],
                body=values["body"],
            )
        except SalesError as error:
            return _error(error)
        body = _detail(proforma, request.user)
        if record.status != "sent":
            body["email_error"] = f"The email could not be sent: {record.error}"
            return Response(body, status=status.HTTP_502_BAD_GATEWAY)
        return Response(body)
