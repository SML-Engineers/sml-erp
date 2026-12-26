"""Past sales invoices API (catch-up, P2-30). Rules live in past_invoices.py. Sales or
Accounting: View to read, Enter to type a draft; recording needs the right to issue tax
invoices (checked in the service)."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounting import catchup
from apps.accounting.models import TaxCode
from apps.core.access import division_scope
from apps.core.permissions import AreaAccess
from apps.masters.models import Customer

from . import invoices, past_invoices
from .models import TaxInvoice
from .services import SalesError


class _Past(APIView):
    permission_classes = [AreaAccess]
    access_area = "sales"
    access_also_area = "accounting"
    access_write_level = "enter"


def _error(error):
    return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)


def _get(user, pk) -> TaxInvoice:
    rows = past_invoices.visible(user).select_related(
        "customer", "division", "currency", "created_by", "issued_by", "journal_entry"
    )
    return get_object_or_404(rows, pk=pk)


def _summary(i: TaxInvoice) -> dict:
    return {
        "id": i.pk,
        "number": i.number or i.catch_up_number,
        "status": i.status,
        "invoice_date": i.invoice_date,
        "division": i.division.code,
        "customer": {"id": i.customer_id, "name": i.customer.name},
        "customer_po": i.customer_po,
        "currency": i.currency.code,
        "total_amount": f"{i.total_amount:.2f}",
        "printed_total": None if i.printed_total is None else f"{i.printed_total:.2f}",
        "created_by": i.created_by.full_name,
    }


def _detail(i: TaxInvoice, user) -> dict:
    body = _summary(i)
    draft = i.status == TaxInvoice.Status.DRAFT
    body |= {
        "supply_date": i.supply_date,
        "notes": i.notes,
        "subtotal": f"{i.subtotal:.2f}",
        "discount_total": f"{i.discount_total:.2f}",
        "tax_total": f"{i.tax_total:.2f}",
        "total_lkr": f"{i.total_lkr:.2f}",
        "lines": [
            {
                "line_no": x.line_no,
                "product_code": x.product_code,
                "description": x.description,
                "unit": x.unit,
                "quantity": f"{x.quantity.normalize():f}",
                "rate": f"{x.rate:.2f}",
                "discount": f"{x.discount:.2f}",
                "amount": f"{x.amount:.2f}",
                "tax_code": x.tax_code.code if x.tax_code else None,
                "tax_amount": f"{x.tax_amount:.2f}",
                "tooling": x.account_id != getattr(_sales_account(i), "account_id", x.account_id),
            }
            for x in i.lines.select_related("tax_code").order_by("line_no")
        ],
        "taxes": [
            {"label": t.label, "rate": f"{t.rate.normalize():f}", "amount": f"{t.amount:.2f}"}
            for t in i.taxes.all()
        ],
        "form_warning": past_invoices.form_differs(
            i.number or i.catch_up_number, i.division, i.invoice_date
        )
        if draft
        else "",
        "journal_entry": None
        if i.journal_entry_id is None
        else {"id": i.journal_entry_id, "number": i.journal_entry.number},
        "issued_by": i.issued_by.full_name if i.issued_by else None,
        "issued_at": i.issued_at,
        "can_edit": draft and invoices.can_prepare(user),
        "can_record": draft and invoices.can_issue_any(user),
    }
    return body


def _sales_account(i: TaxInvoice):
    try:
        return invoices._accounts(i.division)
    except SalesError:
        return None


class LineIn(serializers.Serializer):
    description = serializers.CharField(max_length=2000)
    quantity = serializers.CharField(max_length=30)
    rate = serializers.CharField(max_length=30)
    discount = serializers.CharField(max_length=30, required=False, allow_blank=True)
    unit = serializers.CharField(max_length=20, required=False, allow_blank=True)
    product_code = serializers.CharField(max_length=50, required=False, allow_blank=True)
    tax_code = serializers.CharField(max_length=30, required=False, allow_blank=True)
    tooling = serializers.BooleanField(required=False, default=False)


class PastIn(serializers.Serializer):
    division = serializers.CharField(max_length=10)
    customer = serializers.IntegerField()
    number = serializers.CharField(max_length=60, allow_blank=True)
    invoice_date = serializers.DateField()
    supply_date = serializers.DateField(required=False, allow_null=True)
    customer_po = serializers.CharField(max_length=50, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    printed_total = serializers.CharField(max_length=30)
    lines = LineIn(many=True)


def _values(user, data) -> past_invoices.Values:
    division = division_scope(user).filter(code=data["division"].upper()).first()
    if division is None:
        raise SalesError(f"Division {data['division']} is not one you work in.")
    customer = Customer.objects.filter(pk=data["customer"]).select_related("currency").first()
    if customer is None:
        raise SalesError("Choose the customer.")
    codes = {c.code: c for c in TaxCode.objects.all()}
    lines = []
    for n, x in enumerate(data["lines"], start=1):
        code = (x.get("tax_code") or "").strip()
        if code and code not in codes:
            raise SalesError(f"Line {n}: there is no tax code {code}.")
        lines.append(
            past_invoices.LineInput(
                description=x["description"],
                quantity=x["quantity"],
                rate=x["rate"],
                discount=x.get("discount") or "0",
                unit=x.get("unit") or "pcs",
                product_code=x.get("product_code") or "",
                tax_code=codes.get(code) if code else None,
                tooling=x.get("tooling", False),
            )
        )
    return past_invoices.Values(
        division=division,
        customer=customer,
        number=data["number"],
        invoice_date=data["invoice_date"],
        supply_date=data.get("supply_date"),
        customer_po=data.get("customer_po", ""),
        notes=data.get("notes", ""),
        printed_total=data["printed_total"],
        lines=lines,
    )


class PastListView(_Past):
    """Past invoices, newest first, and the numbers recorded per division and month.
    Filters: month (YYYY-MM), status."""

    def get(self, request):
        rows = past_invoices.visible(request.user).select_related(
            "customer", "division", "currency", "created_by"
        )
        params = request.query_params
        month = params.get("month", "")
        if len(month) == 7 and month[:4].isdigit() and month[5:].isdigit():
            rows = rows.filter(
                invoice_date__year=int(month[:4]), invoice_date__month=int(month[5:])
            )
        if params.get("status") in ("draft", "issued"):
            rows = rows.filter(status=params["status"])
        return Response(
            {
                "period": catchup.as_dict(catchup.current()),
                "can_enter": invoices.can_prepare(request.user),
                "can_record": invoices.can_issue_any(request.user),
                "invoices": [_summary(i) for i in rows.order_by("-invoice_date", "-id")[:1000]],
                "numbering": past_invoices.numbering(request.user),
            }
        )

    def post(self, request):
        body = PastIn(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            made = past_invoices.save(
                request.user, None, _values(request.user, body.validated_data)
            )
        except SalesError as error:
            return _error(error)
        return Response(_detail(_get(request.user, made.pk), request.user), status=201)


class PastDetailView(_Past):
    def get(self, request, pk):
        return Response(_detail(_get(request.user, pk), request.user))

    def put(self, request, pk):
        invoice = _get(request.user, pk)
        body = PastIn(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            past_invoices.save(request.user, invoice, _values(request.user, body.validated_data))
        except SalesError as error:
            return _error(error)
        return Response(_detail(_get(request.user, pk), request.user))

    def delete(self, request, pk):
        try:
            past_invoices.delete(request.user, _get(request.user, pk))
        except SalesError as error:
            return _error(error)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PastRecordView(_Past):
    access_write_level = "view"  # the service requires the right to issue tax invoices

    def post(self, request, pk):
        try:
            past_invoices.record(
                request.user,
                _get(request.user, pk),
                form_confirmed=bool(request.data.get("form_confirmed")),
            )
        except SalesError as error:
            return _error(error)
        return Response(_detail(_get(request.user, pk), request.user))
