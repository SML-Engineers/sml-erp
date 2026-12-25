"""Quotations API (P15-03). Rules live in services.py; every endpoint checks Sales access and
returns only quotations the user may see."""

from decimal import Decimal

from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounting.models import TaxCode
from apps.core import approvals, print_templates
from apps.core.models import ApprovalState, Division
from apps.core.permissions import AreaAccess
from apps.masters.models import Customer, CustomerContact, LabourRole, Machine, Material

from . import (
    costing,
    costing_excel,
    drawing_analysis,
    orders,
    printing,
    proformas,
    quotation_email,
    services,
    workflow,
)
from .document_pdf import screen_taxes
from .models import Quotation, QuotationFile, QuotationImage
from .services import BreakInput, LineInput, SalesError


def _error(error):
    return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)


class _Sales(APIView):
    permission_classes = [AreaAccess]
    access_area = "sales"
    access_write_level = "enter"


def _get(user, pk) -> Quotation:
    return get_object_or_404(services.visible(user), pk=pk)


# --- Output -----------------------------------------------------------------------------


def _summary(q: Quotation, people=None) -> dict:
    row = {
        "id": q.id,
        "number": q.number,
        "revision": q.revision,
        "status": q.status,
        "quote_date": q.quote_date,
        "valid_until": q.valid_until,
        "division": q.division.code,
        "customer": {"id": q.customer_id, "code": q.customer.code, "name": q.customer.name},
        "enquiry_ref": q.enquiry_ref,
        "currency": q.currency.code,
        "total_amount": str(q.total_amount),
        "total_lkr": str(q.total_lkr),
        "created_by": q.created_by.full_name,
    }
    if people is not None:
        # Who it waits for and who last acted (owner, 16 Nov 2026: clear statuses).
        row["people"] = people.get(q.pk)
    return row


def _detail(q: Quotation, user) -> dict:
    body = _summary(q, approvals.people_for(workflow.DOC, [q.pk]))
    contact = q.contact
    body |= {
        "contact": None
        if contact is None
        else {"id": contact.id, "name": contact.name, "email": contact.email},
        "exchange_rate": str(q.exchange_rate),
        "rate_date": q.rate_date,
        "payment_terms": q.payment_terms,
        "delivery_lead_time": q.delivery_lead_time,
        "incoterm": q.incoterm,
        "notes": q.notes,
        "discount_pct": str(q.discount_pct),
        "discount_total": str(q.discount_total),
        "subtotal": str(q.subtotal),
        "tax_total": str(q.tax_total),
        "lines_total": str(sum((line.amount for line in q.lines.all()), Decimal("0"))),
        **screen_taxes(
            q.lines.select_related("tax_code"),
            q.quote_date,
            q.subtotal,
            inside=q.sscl_in_price,
            discount_pct=q.discount_pct,
        ),
        "created_by_id": q.created_by_id,
        "created_at": q.created_at,
        "lines": [
            {
                "id": line.id,
                "line_no": line.line_no,
                "description": line.description,
                "drawing_no": line.drawing_no,
                "drawing_rev": line.drawing_rev,
                "quantity": str(line.quantity),
                "unit": line.unit,
                "min_order_qty": None if line.min_order_qty is None else str(line.min_order_qty),
                "unit_price": str(line.unit_price),
                "is_tooling": line.is_tooling,
                # Sets (owner, 25 Dec 2026): a set line, or a part of the set before it.
                "is_set": line.is_set,
                "set_line_no": None if line.set_line_id is None else line.set_line.line_no,
                "qty_per_set": None if line.qty_per_set is None else str(line.qty_per_set),
                "tax_code": line.tax_code.code if line.tax_code else None,
                "amount": str(line.amount),
                "discount": str(line.discount),
                "tax_amount": str(line.tax_amount),
                "total": str(line.total),
                "breaks": [
                    {"quantity": str(b.quantity), "unit_price": str(b.unit_price)}
                    for b in line.breaks.all()
                ],
            }
            for line in q.lines.select_related("tax_code").prefetch_related("breaks")
        ],
        "files": [
            {
                "id": f.id,
                "line_no": f.line_no,
                "file_name": f.file_name,
                "content_type": f.content_type,
                "size": f.size,
                "uploaded_at": f.uploaded_at,
                "is_supplier_quote": f.is_supplier_quote,
            }
            for f in q.files.all()
        ],
        # Product pictures for the customer, shown to the approver and emailed (4 Nov 2026).
        "images": [
            {
                "id": i.id,
                "file_name": i.file_name,
                "content_type": i.content_type,
                "size": i.size,
                "uploaded_at": i.uploaded_at,
            }
            for i in q.images.all()
        ],
        "can_edit": services.can_edit(user, q),
        "approved_at": q.approved_at,
        "sent_at": q.sent_at,
        "outcome": None
        if not q.outcome_at
        else {
            "reason": q.outcome_reason,
            "reason_label": q.get_outcome_reason_display() if q.outcome_reason else "",
            "note": q.outcome_note,
            "at": q.outcome_at,
            "by": q.outcome_by.full_name if q.outcome_by else "",
        },
        "is_final": workflow.is_final(q),
        "can_submit": workflow.can_submit(user, q),
        "can_approve": workflow.can_approve(user, q),
        "can_mark_sent": workflow.can_mark_sent(user, q),
        "can_record_outcome": workflow.can_record_outcome(user, q),
        "can_revise": workflow.can_revise(user, q),
        # Owner, 20 Nov 2026: "Duplicate" makes a new quotation with the next number.
        "can_duplicate": workflow.can_duplicate(user, q),
        "copied_from": None
        if q.copied_from_id is None
        or not services.visible(user).filter(pk=q.copied_from_id).exists()
        else {"id": q.copied_from_id, "label": q.copied_from.label},
        "can_email": quotation_email.can_email(user, q),
        "can_make_proforma": q.status == Quotation.Status.ACCEPTED
        and q.created_by_id == user.pk
        and services.can_enter(user),
        "can_make_sales_order": q.status == Quotation.Status.ACCEPTED
        and q.created_by_id == user.pk
        and services.can_enter(user),
        "proformas": [
            {"id": p.id, "number": p.number, "status": p.status}
            for p in proformas.visible(user).filter(quotation=q)
        ],
        "sales_orders": [
            {"id": o.id, "number": o.number, "status": o.status}
            for o in orders.visible(user).filter(quotation=q)
        ],
        "emails": quotation_email.history(q),
        "approval": _approval(q),
        "revisions": [
            {"id": r.id, "revision": r.revision, "status": r.status, "quote_date": r.quote_date}
            for r in workflow.revisions(q)
            if services.visible(user).filter(pk=r.pk).exists()
        ],
        # Whether this user may open the costing (P15-04); the costing itself is only ever
        # sent by the costing endpoint, never with the quotation.
        "can_see_costing": costing.can_see(user, q),
    }
    if body["can_see_costing"]:
        # The Director's warnings come from the costing: shown only to those who see it.
        found = workflow.review(q)
        body["review"] = {
            key: (str(value) if isinstance(value, Decimal) else value)
            for key, value in found.items()
        }
    return body


def _approval(q: Quotation) -> dict | None:
    state = approvals.state_of(workflow.DOC, q.pk)
    if state is None:
        return None
    waiting_with = ""
    if state.status == ApprovalState.Status.IN_PROGRESS:
        step = next(s for s in state.route if s["level"] == state.current_level)
        waiting_with = step["role_name"]
    return {
        "status": state.status,
        "waiting_with": waiting_with,
        "history": sorted(
            [
                {
                    "action": row.action,
                    "action_label": row.get_action_display(),
                    "level": row.level,
                    "by": row.user.full_name,
                    "at": row.acted_at,
                    "reason": row.reason,
                }
                for row in approvals.history(workflow.DOC, q.pk)
            ]
            + _after_approval(q),
            key=lambda h: h["at"],
        ),
    }


def _after_approval(q: Quotation) -> list[dict]:
    """Marked as sent and the outcome, with who and when (testing T16, 20 Nov 2026: the
    history showed only "Submitted" and "Approved")."""
    rows = []
    if q.sent_at:
        rows.append(
            {
                "action": "sent",
                "action_label": "Marked as sent to the customer",
                "level": None,
                "by": q.sent_by.full_name if q.sent_by_id else "",
                "at": q.sent_at,
                "reason": "",
            }
        )
    if q.outcome_at and q.status in (Quotation.Status.ACCEPTED, Quotation.Status.LOST):
        why = q.get_outcome_reason_display() if q.outcome_reason else ""
        rows.append(
            {
                "action": "outcome",
                "action_label": "Customer accepted"
                if q.status == Quotation.Status.ACCEPTED
                else "Customer did not accept",
                "level": None,
                "by": q.outcome_by.full_name if q.outcome_by_id else "",
                "at": q.outcome_at,
                "reason": " · ".join(x for x in (why, q.outcome_note) if x),
            }
        )
    return rows


# --- Input ------------------------------------------------------------------------------


class BreakSerializer(serializers.Serializer):
    quantity = serializers.CharField(max_length=30)
    unit_price = serializers.CharField(max_length=30)


class LineSerializer(serializers.Serializer):
    id = serializers.IntegerField(required=False, allow_null=True)
    description = serializers.CharField(allow_blank=True)
    drawing_no = serializers.CharField(max_length=50, required=False, allow_blank=True)
    drawing_rev = serializers.CharField(max_length=20, required=False, allow_blank=True)
    # A part of a set has no quantity or price of its own (they come from its set).
    quantity = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    unit = serializers.CharField(max_length=20, required=False, allow_blank=True)
    min_order_qty = serializers.CharField(
        max_length=30, required=False, allow_blank=True, allow_null=True
    )
    unit_price = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    tax_code = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True
    )
    breaks = BreakSerializer(many=True, required=False)
    is_tooling = serializers.BooleanField(required=False, default=False)
    is_set = serializers.BooleanField(required=False, default=False)
    qty_per_set = serializers.CharField(
        max_length=30, required=False, allow_blank=True, allow_null=True
    )


class QuotationInput(serializers.Serializer):
    customer = serializers.IntegerField(required=False)
    contact = serializers.IntegerField(required=False, allow_null=True)
    division = serializers.CharField(max_length=2, required=False)
    currency = serializers.CharField(max_length=3, required=False, allow_blank=True)
    valid_until = serializers.DateField(required=False)
    enquiry_ref = serializers.CharField(max_length=100, required=False, allow_blank=True)
    payment_terms = serializers.CharField(max_length=200, required=False, allow_blank=True)
    delivery_lead_time = serializers.CharField(max_length=100, required=False, allow_blank=True)
    incoterm = serializers.CharField(max_length=3, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    discount_pct = serializers.CharField(
        max_length=10, required=False, allow_blank=True, allow_null=True
    )
    sscl_in_price = serializers.BooleanField(required=False, allow_null=True)
    lines = LineSerializer(many=True)


def _values(data: dict) -> tuple[dict, list[LineInput]]:
    """Turn the request into the service's inputs; unknown references become errors."""
    values = {}
    if "customer" in data:
        values["customer"] = Customer.objects.filter(pk=data["customer"]).first()
    if "contact" in data:
        values["contact"] = (
            None
            if data["contact"] is None
            else CustomerContact.objects.filter(pk=data["contact"]).first() or "unknown"
        )
    if "division" in data:
        values["division"] = Division.objects.filter(code=data["division"].upper()).first()
    for name in (
        "currency",
        "valid_until",
        "enquiry_ref",
        "payment_terms",
        "delivery_lead_time",
        "incoterm",
        "notes",
        "discount_pct",
        "sscl_in_price",
    ):
        if name in data:
            values[name] = data[name]
    lines = []
    for n, line in enumerate(data["lines"], start=1):
        code = (line.get("tax_code") or "").strip().upper()
        tax_code = None
        if code:
            tax_code = TaxCode.objects.filter(code=code).first()
            if tax_code is None:
                raise SalesError(f"Line {n}: there is no tax code {code}.")
        lines.append(
            LineInput(
                description=line["description"],
                quantity=line["quantity"],
                unit_price=line["unit_price"],
                drawing_no=line.get("drawing_no", ""),
                drawing_rev=line.get("drawing_rev", ""),
                unit=line.get("unit") or "pcs",
                min_order_qty=line.get("min_order_qty"),
                tax_code=tax_code,
                breaks=[BreakInput(b["quantity"], b["unit_price"]) for b in line.get("breaks", [])],
                id=line.get("id"),
                is_tooling=line.get("is_tooling", False),
                is_set=line.get("is_set", False),
                qty_per_set=line.get("qty_per_set"),
            )
        )
    return values, lines


# --- Views ------------------------------------------------------------------------------


class QuotationListView(_Sales):
    def get(self, request):
        rows = services.visible(request.user).select_related(
            "division", "customer", "currency", "created_by"
        )
        rows = services.search(rows, request.query_params.get("q", ""))
        params = request.query_params
        if params.get("status"):
            rows = rows.filter(status__in=params["status"].split(","))
        if params.get("division"):
            rows = rows.filter(division__code=params["division"].upper())
        if params.get("customer"):
            rows = rows.filter(customer_id=params["customer"])
        if params.get("waiting") == "me":
            waiting = approvals.waiting_for(request.user, workflow.DOC)
            rows = rows.filter(pk__in=[state.document_id for state in waiting])
        rows = list(rows[:2000])
        people = approvals.people_for(workflow.DOC, [q.pk for q in rows])
        return Response([_summary(q, people) for q in rows])

    def post(self, request):
        data = QuotationInput(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            values, lines = _values(data.validated_data)
            quotation = services.save(request.user, None, lines=lines, **values)
        except SalesError as error:
            return _error(error)
        return Response(_detail(quotation, request.user), status=status.HTTP_201_CREATED)


class QuotationDetailView(_Sales):
    def get(self, request, pk):
        return Response(_detail(_get(request.user, pk), request.user))

    def put(self, request, pk):
        quotation = _get(request.user, pk)
        data = QuotationInput(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            values, lines = _values(data.validated_data)
            quotation = services.save(request.user, quotation, lines=lines, **values)
        except SalesError as error:
            return _error(error)
        return Response(_detail(quotation, request.user))


class QuotationFileListView(_Sales):
    parser_classes = [MultiPartParser]

    def post(self, request, pk):
        quotation = _get(request.user, pk)
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return _error("Choose a file to attach.")
        line = str(request.data.get("line_no", "")).strip()
        if line and not line.isdigit():
            return _error("The line number must be a whole number.")
        try:
            _record, warnings = services.add_file(
                request.user,
                quotation,
                uploaded,
                int(line) if line else None,
                supplier_quote=str(request.data.get("supplier_quote", "")).lower() in ("1", "true"),
            )
        except SalesError as error:
            return _error(error)
        body = _detail(Quotation.objects.get(pk=quotation.pk), request.user)
        body["upload_warnings"] = warnings
        return Response(body, status=status.HTTP_201_CREATED)


class QuotationFileDetailView(_Sales):
    def get(self, request, pk, file_pk):
        quotation = _get(request.user, pk)
        record = get_object_or_404(QuotationFile, pk=file_pk, quotation=quotation)
        return FileResponse(
            record.file.open("rb"),
            content_type=record.content_type,
            filename=record.file_name,
            as_attachment=request.query_params.get("download") in ("1", "true"),
        )

    def delete(self, request, pk, file_pk):
        quotation = _get(request.user, pk)
        record = get_object_or_404(QuotationFile, pk=file_pk, quotation=quotation)
        try:
            services.remove_file(request.user, record)
        except SalesError as error:
            return _error(error)
        return Response(_detail(Quotation.objects.get(pk=quotation.pk), request.user))


class QuotationImageListView(_Sales):
    parser_classes = [MultiPartParser]

    def post(self, request, pk):
        quotation = _get(request.user, pk)
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return _error("Choose a picture to add.")
        try:
            services.add_image(request.user, quotation, uploaded)
        except SalesError as error:
            return _error(error)
        body = _detail(Quotation.objects.get(pk=quotation.pk), request.user)
        return Response(body, status=status.HTTP_201_CREATED)


class QuotationImageDetailView(_Sales):
    def get(self, request, pk, image_pk):
        quotation = _get(request.user, pk)
        record = get_object_or_404(QuotationImage, pk=image_pk, quotation=quotation)
        return FileResponse(
            record.file.open("rb"),
            content_type=record.content_type,
            filename=record.file_name,
            as_attachment=request.query_params.get("download") in ("1", "true"),
        )

    def delete(self, request, pk, image_pk):
        quotation = _get(request.user, pk)
        record = get_object_or_404(QuotationImage, pk=image_pk, quotation=quotation)
        try:
            services.remove_image(request.user, record)
        except SalesError as error:
            return _error(error)
        return Response(_detail(Quotation.objects.get(pk=quotation.pk), request.user))


# --- Costing (P15-04): internal only, for those who may see it --------------------------


class OperationSerializer(serializers.Serializer):
    machine = serializers.IntegerField(allow_null=True)
    minutes = serializers.CharField(max_length=30, allow_blank=True)
    description = serializers.CharField(max_length=100, required=False, allow_blank=True)


class ExtraSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=100, allow_blank=True)
    amount = serializers.CharField(max_length=30, allow_blank=True)
    per_order = serializers.BooleanField(required=False, default=False)


class LabourSerializer(serializers.Serializer):
    role = serializers.IntegerField(allow_null=True)
    hours = serializers.CharField(max_length=30, allow_blank=True)
    description = serializers.CharField(max_length=100, required=False, allow_blank=True)
    per_order = serializers.BooleanField(required=False, default=False)


class MaterialItemSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=200, allow_blank=True)
    specification = serializers.CharField(max_length=200, required=False, allow_blank=True)
    quantity = serializers.CharField(max_length=30, allow_blank=True)
    unit = serializers.CharField(max_length=20, required=False, allow_blank=True)
    unit_cost = serializers.CharField(max_length=30, allow_blank=True)
    per_order = serializers.BooleanField(required=False, default=False)
    price_basis = serializers.ChoiceField(choices=["unit", "total"], required=False, default="unit")
    supplier_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    supplier_ref = serializers.CharField(max_length=50, required=False, allow_blank=True)
    supplier_quote_date = serializers.DateField(required=False, allow_null=True)
    supplier_file = serializers.IntegerField(required=False, allow_null=True, min_value=1)


def _optional_text():
    return serializers.CharField(max_length=30, required=False, allow_blank=True, allow_null=True)


class CostingInputSerializer(serializers.Serializer):
    material = serializers.IntegerField(required=False, allow_null=True)
    size_a_mm = _optional_text()
    size_b_mm = _optional_text()
    length_mm = _optional_text()
    cutting_allowance_mm = _optional_text()
    weight_kg = _optional_text()
    setup_hours = _optional_text()
    overhead_pct = _optional_text()
    margin_pct = _optional_text()
    notes = serializers.CharField(required=False, allow_blank=True)
    operations = OperationSerializer(many=True, required=False)
    extras = ExtraSerializer(many=True, required=False)
    labour = LabourSerializer(many=True, required=False)
    material_items = MaterialItemSerializer(many=True, required=False)
    method = serializers.ChoiceField(
        choices=["machining", "moulding"], required=False, allow_null=True
    )
    masterbatch = serializers.IntegerField(required=False, allow_null=True)
    masterbatch_pct = _optional_text()
    part_weight_g = _optional_text()
    runner_weight_g = _optional_text()
    cavities = _optional_text()
    machine = serializers.IntegerField(required=False, allow_null=True)
    cycle_time_s = _optional_text()
    reject_pct = _optional_text()
    packing_amount = _optional_text()
    packing_per = serializers.CharField(max_length=10, required=False, allow_blank=True)
    pcs_per_carton = _optional_text()
    tooling = serializers.CharField(max_length=10, required=False, allow_blank=True)
    tooling_cost = _optional_text()
    tooling_qty = _optional_text()


def _record(model, pk, what: str):
    if pk is None:
        return None
    rows = model.objects.select_related("section") if model is Machine else model.objects
    record = rows.filter(pk=pk).first()
    if record is None:
        raise SalesError(f"That {what} does not exist.")
    return record


def _costing_input(data: dict) -> costing.CostingInput:
    material = _record(Material, data.get("material"), "material")
    operations = []
    for op in data.get("operations", []):
        machine = None
        if op["machine"] is not None:
            machine = Machine.objects.select_related("section").filter(pk=op["machine"]).first()
        operations.append(
            costing.OperationInput(
                machine=machine, minutes=op["minutes"], description=op.get("description", "")
            )
        )
    return costing.CostingInput(
        material=material,
        operations=operations,
        extras=[
            costing.ExtraInput(e["description"], e["amount"], e.get("per_order", False))
            for e in data.get("extras", [])
        ],
        labour=[
            costing.LabourInput(
                role=_record(LabourRole, x["role"], "labour role"),
                hours=x["hours"],
                description=x.get("description", ""),
                per_order=x.get("per_order", False),
            )
            for x in data.get("labour", [])
        ],
        material_items=[
            costing.MaterialItemInput(
                description=i["description"],
                quantity=i["quantity"],
                unit_cost=i["unit_cost"],
                specification=i.get("specification", ""),
                unit=i.get("unit", ""),
                per_order=i.get("per_order", False),
                price_basis=i.get("price_basis", "unit"),
                supplier_name=i.get("supplier_name", ""),
                supplier_ref=i.get("supplier_ref", ""),
                supplier_quote_date=i.get("supplier_quote_date"),
                supplier_file=i.get("supplier_file"),
            )
            for i in data.get("material_items", [])
        ],
        notes=data.get("notes", ""),
        method=data.get("method"),
        masterbatch=_record(Material, data.get("masterbatch"), "masterbatch"),
        machine=_record(Machine, data.get("machine"), "machine"),
        packing_per=data.get("packing_per") or "piece",
        tooling=data.get("tooling") or "none",
        **{
            name: data.get(name)
            for name in (
                "masterbatch_pct",
                "part_weight_g",
                "runner_weight_g",
                "cavities",
                "cycle_time_s",
                "reject_pct",
                "packing_amount",
                "pcs_per_carton",
                "tooling_cost",
                "tooling_qty",
                "size_a_mm",
                "size_b_mm",
                "length_mm",
                "cutting_allowance_mm",
                "weight_kg",
                "setup_hours",
                "overhead_pct",
                "margin_pct",
            )
        },
    )


def _costing_quotation(request, pk) -> Quotation:
    """The quotation, if the user may see it at all (404 otherwise), and only if they may
    see its costing (403 otherwise)."""
    quotation = _get(request.user, pk)
    if not costing.can_see(request.user, quotation):
        raise PermissionDenied(
            "The costing is seen by the quotation's creator, the Sales Manager, the "
            "Accountant and the Director."
        )
    return quotation


class QuotationCostingView(_Sales):
    def get(self, request, pk):
        quotation = _costing_quotation(request, pk)
        return Response(costing.page(request.user, quotation))


class QuotationLineCostingView(_Sales):
    def put(self, request, pk, line_no):
        quotation = _costing_quotation(request, pk)
        data = CostingInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            entered = _costing_input(data.validated_data)
            costing.save(request.user, quotation, line_no, entered)
        except SalesError as error:
            return _error(error)
        return Response(costing.page(request.user, Quotation.objects.get(pk=quotation.pk)))

    def delete(self, request, pk, line_no):
        quotation = _costing_quotation(request, pk)
        try:
            costing.remove(request.user, quotation, line_no)
        except SalesError as error:
            return _error(error)
        return Response(costing.page(request.user, Quotation.objects.get(pk=quotation.pk)))


class QuotationLineUsePriceView(_Sales):
    """Owner, 19 Nov 2026: "Use this price" puts the costing's suggested price on the line."""

    access_write_level = "enter"

    def post(self, request, pk, line_no):
        quotation = _costing_quotation(request, pk)
        try:
            costing.use_price(
                request.user,
                quotation,
                line_no,
                request.data.get("quantity"),
                round_to=request.data.get("round_to"),
                mode=request.data.get("round_mode") or "nearest",
            )
        except SalesError as error:
            return _error(error)
        return Response(costing.page(request.user, Quotation.objects.get(pk=quotation.pk)))


# --- Workshop quotations from drawings (owner, 24 Dec 2026) -------------------------------

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(content: bytes, name: str) -> HttpResponse:
    response = HttpResponse(content, content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


class DrawingAnalysisView(_Sales):
    """Claude's proposal from a line's drawings: ask for one (POST), or read the latest."""

    access_write_level = "enter"

    def get(self, request, pk, line_no):
        quotation = _costing_quotation(request, pk)
        latest = drawing_analysis.latest(quotation, line_no)
        return Response(
            {
                "configured": drawing_analysis.is_configured(),
                "analysis": None if latest is None else drawing_analysis.body(latest),
                "earlier": drawing_analysis.earlier(quotation, line_no),
                "original": drawing_analysis.original(quotation, line_no),
                "sections": drawing_analysis.sections(quotation),
            }
        )

    def post(self, request, pk, line_no):
        quotation = _costing_quotation(request, pk)
        try:
            sections = request.data.get("sections") or []
            if not isinstance(sections, list):
                raise SalesError("Choose machine types from the list.")
            analysis = drawing_analysis.start(
                request.user,
                quotation,
                line_no,
                str(request.data.get("instructions", "")),
                control=str(request.data.get("control") or drawing_analysis.ANY),
                section_ids=sections,
            )
        except SalesError as error:
            return _error(error)
        analysis.refresh_from_db()
        return Response(
            {"configured": True, "analysis": drawing_analysis.body(analysis)},
            status=status.HTTP_202_ACCEPTED,
        )


class MaterialListReadView(_Sales):
    """Read the quotation maker's Excel material list for a line. Nothing is saved: the rows
    go into the costing page, to be checked and saved with the costing."""

    access_write_level = "enter"
    parser_classes = [MultiPartParser]

    def post(self, request, pk, line_no):
        quotation = _costing_quotation(request, pk)
        if not services.can_edit(request.user, quotation):
            return _error("Only the person who made the quotation changes its costing.")
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return _error("Choose the Excel file of materials.")
        if uploaded.size > costing_excel.MAX_BYTES:
            return _error("The file must be 5 MB or smaller.")
        try:
            items = costing_excel.read_material_list(uploaded.read())
        except SalesError as error:
            return _error(error)
        return Response({"line_no": line_no, "items": items})


class MaterialTemplateView(_Sales):
    def get(self, request):
        return _xlsx(costing_excel.material_template(), "material-list-template.xlsx")


class CostingWorkbookView(_Sales):
    """The offer and its full costing as Excel: internal, for those who see the costing."""

    def get(self, request, pk):
        quotation = _costing_quotation(request, pk)
        name = f"{quotation.number}-Rev{quotation.revision}-costing.xlsx"
        return _xlsx(costing_excel.costing_workbook(quotation), name)


# --- Approval, sending, outcome and revisions (P15-06) -----------------------------------


class _Action(_Sales):
    def _run(self, request, pk, action):
        quotation = _get(request.user, pk)
        try:
            result = action(quotation)
        except SalesError as error:
            return _error(error)
        return Response(_detail(Quotation.objects.get(pk=result.pk), request.user))


class QuotationSubmitView(_Action):
    access_write_level = "enter"

    def post(self, request, pk):
        comment = str(request.data.get("comment", ""))
        return self._run(request, pk, lambda q: workflow.submit(request.user, q, comment))


class QuotationApproveView(_Action):
    access_write_level = "approve"

    def post(self, request, pk):
        comment = str(request.data.get("comment", ""))
        return self._run(request, pk, lambda q: workflow.approve(request.user, q, comment))


class QuotationReturnView(_Action):
    access_write_level = "approve"

    def post(self, request, pk):
        reason = str(request.data.get("reason", ""))
        return self._run(request, pk, lambda q: workflow.send_back(request.user, q, reason))


class QuotationSentView(_Action):
    # The creator (Sales: Enter) or the Sales Manager (Sales: Approve); the service decides.
    access_write_level = "view"

    def post(self, request, pk):
        return self._run(request, pk, lambda q: workflow.mark_sent(request.user, q))


class QuotationOutcomeView(_Action):
    access_write_level = "view"

    def post(self, request, pk):
        outcome = str(request.data.get("outcome", ""))
        if outcome not in ("accepted", "lost"):
            return _error("Choose won (accepted) or lost.")
        return self._run(
            request,
            pk,
            lambda q: workflow.record_outcome(
                request.user,
                q,
                accepted=outcome == "accepted",
                reason=str(request.data.get("reason", "")),
                note=str(request.data.get("note", "")),
            ),
        )


class QuotationReviseView(_Action):
    access_write_level = "enter"

    def post(self, request, pk):
        quotation = _get(request.user, pk)
        try:
            # A fresh validity period unless the person unticks it (owner, 5 Dec 2026).
            fresh = request.data.get("fresh_validity", True) not in (False, "false", "0", 0)
            new = workflow.revise(request.user, quotation, fresh_validity=fresh)
        except SalesError as error:
            return _error(error)
        return Response(_detail(new, request.user), status=status.HTTP_201_CREATED)


class QuotationDuplicateView(_Action):
    access_write_level = "enter"

    def post(self, request, pk):
        quotation = _get(request.user, pk)
        try:
            new = workflow.duplicate(request.user, quotation)
        except SalesError as error:
            return _error(error)
        return Response(_detail(new, request.user), status=status.HTTP_201_CREATED)


# --- Printed quotation and email (P15-07) -------------------------------------------------


class QuotationPdfView(_Sales):
    """The customer's copy as a PDF. Anyone who sees the quotation may print it; until the
    Director approves it, it is marked NOT APPROVED – DRAFT."""

    def get(self, request, pk):
        quotation = _get(request.user, pk)
        name = quotation.label.replace(" ", "-")
        with print_templates.choosing(request.query_params.get("template")):
            pdf = printing.render(quotation)
        response = HttpResponse(pdf, content_type="application/pdf")
        disposition = "attachment" if request.query_params.get("download") else "inline"
        response["Content-Disposition"] = f'{disposition}; filename="Quotation-{name}.pdf"'
        return response


class EmailInput(serializers.Serializer):
    to = serializers.ListField(child=serializers.CharField(max_length=254), max_length=20)
    cc = serializers.ListField(
        child=serializers.CharField(max_length=254), max_length=20, required=False
    )
    subject = serializers.CharField(max_length=200)
    body = serializers.CharField(max_length=20000)
    include_images = serializers.BooleanField(required=False, default=True)
    # Uploaded files under "Drawings and files" to attach: none unless ticked.
    files = serializers.ListField(
        child=serializers.IntegerField(min_value=1), max_length=50, required=False
    )


class QuotationEmailView(_Sales):
    # The creator (Sales: Enter) or the Sales Manager (Sales: Approve); the service decides.
    access_write_level = "view"

    def get(self, request, pk):
        quotation = _get(request.user, pk)
        try:
            return Response(quotation_email.draft(request.user, quotation))
        except SalesError as error:
            return _error(error)

    def post(self, request, pk):
        quotation = _get(request.user, pk)
        data = EmailInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        try:
            record = quotation_email.send(
                request.user,
                quotation,
                to=values["to"],
                cc=values.get("cc", []),
                subject=values["subject"],
                body=values["body"],
                include_images=values.get("include_images", True),
                file_ids=values.get("files", []),
            )
        except SalesError as error:
            return _error(error)
        body = _detail(Quotation.objects.get(pk=quotation.pk), request.user)
        if record.status != "sent":
            body["email_error"] = f"The email could not be sent: {record.error}"
            return Response(body, status=status.HTTP_502_BAD_GATEWAY)
        return Response(body)
