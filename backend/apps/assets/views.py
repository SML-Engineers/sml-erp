"""Fixed asset API (P2-19). Rules live in services.py; Accounting access is needed."""

from datetime import date

from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import approvals
from apps.core.models import Division
from apps.core.permissions import AreaAccess
from apps.masters.models import CompanyAccount, Machine

from . import services
from .models import (
    Approval,
    AssetClass,
    AssetClassRate,
    AssetDisposal,
    AssetTerms,
    DepreciationRun,
)
from .services import AssetError


class _Assets(APIView):
    permission_classes = [AreaAccess]
    access_area = "accounting"
    access_write_level = "enter"


def _error(error):
    return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _m(value) -> str:
    return f"{value:.2f}"


def _class(c: AssetClass) -> dict:
    today = date.today()
    current = services.rate_on(c, today)
    return {
        "id": c.pk,
        "code": c.code,
        "name": c.name,
        "cost_account": c.cost_account.number,
        "accumulated_account": c.accumulated_account.number,
        "expense_account": c.expense_account.number,
        "is_active": c.is_active,
        "current": None
        if current is None
        else {
            "method": current.method,
            "rate": f"{current.rate.normalize():f}",
            "life_years": current.life_years,
            "from": current.effective_from,
        },
        "rates": [
            {
                "id": r.pk,
                "effective_from": r.effective_from,
                "method": r.method,
                "rate": f"{r.rate.normalize():f}",
                "life_years": r.life_years,
                "status": r.status,
                "reason": r.reason,
            }
            for r in c.rates.all()
        ],
    }


class ClassListView(_Assets):
    def get(self, request):
        rows = AssetClass.objects.select_related(
            "cost_account", "accumulated_account", "expense_account"
        ).prefetch_related("rates")
        return Response([_class(c) for c in rows])


class ClassRateView(_Assets):
    def post(self, request, pk):
        found = get_object_or_404(AssetClass, pk=pk)
        try:
            services.add_rate(
                request.user,
                found,
                effective_from=_day(request.data.get("effective_from")) or date.today(),
                method=str(request.data.get("method") or ""),
                rate=request.data.get("rate", ""),
                life_years=request.data.get("life_years"),
                reason=str(request.data.get("reason") or ""),
            )
        except AssetError as error:
            return _error(error)
        return Response(_class(AssetClass.objects.get(pk=pk)), status=status.HTTP_201_CREATED)


def _disposal(d: AssetDisposal, user=None) -> dict:
    row = {
        "id": d.pk,
        "disposed_on": d.disposed_on,
        "proceeds": _m(d.proceeds),
        "account": None if d.account_id is None else d.account.name,
        "reason": d.reason,
        "status": d.status,
        "by": d.created_by.full_name,
    }
    if user is not None:
        row["can_decide"] = _can(user, "asset_disposal", d.pk)
    return row


def _asset(a, user=None) -> dict:
    charged = services.accumulated(a)
    disposed = a.status == "disposed"
    if disposed:
        waiting = None
    elif hasattr(a, "waiting_disposals"):  # prefetched for the register
        waiting = next(iter(a.waiting_disposals), None)
    else:
        waiting = (
            a.disposals.filter(status=Approval.AWAITING)
            .select_related("account", "created_by")
            .first()
        )
    return {
        "id": a.pk,
        "code": a.code,
        "name": a.name,
        "asset_class": {
            "id": a.asset_class_id,
            "code": a.asset_class.code,
            "name": a.asset_class.name,
        },
        "division": a.division.code,
        "machine": None if a.machine_id is None else {"id": a.machine_id, "code": a.machine.code},
        "serial_no": a.serial_no,
        "supplier": a.supplier,
        "acquisition_date": a.acquisition_date,
        "depreciation_from": a.depreciation_from,
        "cost": _m(a.cost),
        "residual_value": _m(a.residual_value),
        "accumulated": _m(charged),
        # A disposed asset has left the books (round 8): its book value is nil, as in the
        # ledger, and the gain or loss was posted when it went.
        "book_value": _m(0 if disposed else a.cost - charged),
        "status": a.status,
        "disposed_on": a.disposed_on,
        "proceeds": _m(a.proceeds),
        "disposal_reason": a.disposal_reason,
        "shot_count": a.shot_count,
        "notes": a.notes,
        "terms": _terms_now(a),
        "disposal_waiting": None if waiting is None else _disposal(waiting, user),
    }


def _terms_row(t: AssetTerms) -> dict:
    return {
        "id": t.pk,
        "effective_from": t.effective_from,
        "method": t.method,
        "rate": f"{t.rate.normalize():f}",
        "life_years": t.life_years,
        "status": t.status,
        "reason": t.reason,
    }


def _terms_now(a) -> dict | None:
    """The terms in force now, or the first ones still waiting."""
    found = (
        services.terms_on(a, date.today())
        or a.terms.exclude(status=Approval.REJECTED).order_by("effective_from").first()
    )
    return None if found is None else _terms_row(found)


class AssetListView(_Assets):
    def get(self, request):
        rows = (
            services.visible(request.user)
            .select_related("asset_class", "division", "machine")
            .prefetch_related(
                Prefetch(
                    "disposals",
                    queryset=AssetDisposal.objects.filter(status=Approval.AWAITING).select_related(
                        "account", "created_by"
                    ),
                    to_attr="waiting_disposals",
                )
            )
        )
        if request.query_params.get("status"):
            rows = rows.filter(status=request.query_params["status"])
        return Response([_asset(a) for a in rows[:3000]])

    def post(self, request):
        data = request.data
        try:
            made = services.register(
                request.user,
                asset_class=AssetClass.objects.filter(pk=data.get("asset_class") or 0).first(),
                division=Division.objects.filter(
                    code=str(data.get("division") or "").upper()
                ).first(),
                name=str(data.get("name") or ""),
                acquisition_date=_day(data.get("acquisition_date")),
                cost=data.get("cost", ""),
                depreciation_from=_day(data.get("depreciation_from")),
                residual_value=data.get("residual_value") or "0",
                opening_accumulated=data.get("opening_accumulated") or "0",
                machine=Machine.objects.filter(pk=data.get("machine") or 0)
                .select_related("section")
                .first(),
                serial_no=str(data.get("serial_no") or ""),
                supplier=str(data.get("supplier") or ""),
                notes=str(data.get("notes") or ""),
                method=str(data.get("method") or ""),
                rate=data.get("rate"),
                life_years=data.get("life_years"),
                terms_reason=str(data.get("terms_reason") or ""),
            )
        except AssetError as error:
            return _error(error)
        return Response(_asset(made), status=status.HTTP_201_CREATED)


class AssetDetailView(_Assets):
    def get(self, request, pk):
        found = get_object_or_404(services.visible(request.user), pk=pk)
        body = _asset(found, request.user)
        body["depreciation"] = [
            {
                "month_end": line.run.month_end,
                "rate": f"{line.rate.normalize():f}",
                "method": line.method,
                "amount": _m(line.amount),
                "posted": line.run.status == DepreciationRun.Status.POSTED,
            }
            for line in found.depreciation.select_related("run").order_by("run__month_end")
        ]
        body["all_terms"] = [_terms_row(t) for t in found.terms.all()]
        return Response(body)

    def patch(self, request, pk):
        found = get_object_or_404(services.visible(request.user), pk=pk)
        try:
            saved = services.update(request.user, found, dict(request.data))
        except AssetError as error:
            return _error(error)
        return Response(_asset(saved))


class DisposeView(_Assets):
    """The Accountant records a sale or scrapping; it waits for the Director (round 8)."""

    def post(self, request, pk):
        found = get_object_or_404(services.visible(request.user), pk=pk)
        account = CompanyAccount.objects.filter(pk=request.data.get("account") or 0).first()
        try:
            services.dispose(
                request.user,
                found,
                disposed_on=_day(request.data.get("disposed_on")),
                proceeds=request.data.get("proceeds") or "0",
                account=account,
                reason=str(request.data.get("reason") or ""),
            )
        except AssetError as error:
            return _error(error)
        found.refresh_from_db()
        return Response(_asset(found, request.user), status=status.HTTP_201_CREATED)


def _run(r: DepreciationRun) -> dict:
    return {
        "id": r.pk,
        "month_end": r.month_end,
        "status": r.status,
        "total": _m(r.total),
        "journal_entry": r.journal_entry.number if r.journal_entry_id else None,
        "prepared_by": r.prepared_by.full_name,
        "posted_by": r.posted_by.full_name if r.posted_by_id else None,
        "lines": [
            {
                "asset": {"id": x.asset_id, "code": x.asset.code, "name": x.asset.name},
                "division": x.asset.division.code,
                "method": x.method,
                "rate": f"{x.rate.normalize():f}",
                "book_value_before": _m(x.book_value_before),
                "amount": _m(x.amount),
            }
            for x in r.lines.select_related("asset__division")
        ],
    }


class RunListView(_Assets):
    def get(self, request):
        rows = DepreciationRun.objects.select_related("journal_entry", "prepared_by", "posted_by")
        upcoming = services.next_month()
        return Response({"next_month": upcoming, "runs": [_run(r) for r in rows[:120]]})

    def post(self, request):
        try:
            made = services.prepare(
                request.user, _day(request.data.get("month_end")) or date.today()
            )
        except AssetError as error:
            return _error(error)
        return Response(_run(made), status=status.HTTP_201_CREATED)


class RunActionView(_Assets):
    action = "post"

    def post(self, request, pk):
        run = get_object_or_404(DepreciationRun, pk=pk)
        try:
            if self.action == "post":
                run = services.post(request.user, run)
            else:
                services.discard(request.user, run)
                return Response(status=status.HTTP_204_NO_CONTENT)
        except AssetError as error:
            return _error(error)
        return Response(_run(run))


class TermsView(_Assets):
    """The Accountant proposes new depreciation terms for an asset."""

    def post(self, request, pk):
        found = get_object_or_404(services.visible(request.user), pk=pk)
        data = request.data
        try:
            services.propose_terms(
                request.user,
                found,
                effective_from=_day(data.get("effective_from")),
                method=str(data.get("method") or ""),
                rate=data.get("rate"),
                life_years=data.get("life_years"),
                reason=str(data.get("reason") or ""),
            )
        except AssetError as error:
            return _error(error)
        return Response(_asset(found), status=status.HTTP_201_CREATED)


class SendAllView(_Assets):
    def post(self, request):
        try:
            sent = services.send_all(request.user)
        except AssetError as error:
            return _error(error)
        return Response({"sent": sent})


class _Decisions(_Assets):
    """The Director decides; the approval engine checks who may (accounting, view)."""

    access_write_level = "view"


def _can(user, document_type: str, pk: int) -> bool:
    state = approvals.state_of(document_type, pk)
    return state is not None and not approvals.why_not(user, state)


class WaitingView(_Decisions):
    """Class defaults and asset terms waiting for the Director."""

    def get(self, request):
        user = request.user
        rates = AssetClassRate.objects.filter(status=Approval.AWAITING).select_related(
            "asset_class", "set_by"
        )
        terms = AssetTerms.objects.filter(
            status=Approval.AWAITING, asset__in=services.visible(user)
        ).select_related("asset", "asset__asset_class", "created_by")
        disposals = AssetDisposal.objects.filter(
            status=Approval.AWAITING, asset__in=services.visible(user)
        ).select_related("asset", "asset__asset_class", "account", "created_by")
        missing = (
            services.visible(user)
            .filter(status="active")
            .exclude(terms__status__in=[Approval.APPROVED, Approval.AWAITING])
            .distinct()
            .count()
        )
        return Response(
            {
                "rates": [
                    {
                        "id": r.pk,
                        "asset_class": r.asset_class.name,
                        "effective_from": r.effective_from,
                        "method": r.method,
                        "rate": f"{r.rate.normalize():f}",
                        "life_years": r.life_years,
                        "reason": r.reason,
                        "by": r.set_by.full_name if r.set_by_id else "",
                        "can_decide": _can(user, "asset_class_rate", r.pk),
                    }
                    for r in rates
                ],
                "terms": [
                    _terms_row(t)
                    | {
                        "asset": t.asset.code,
                        "asset_name": t.asset.name,
                        "asset_class": t.asset.asset_class.name,
                        "cost": _m(t.asset.cost),
                        "by": t.created_by.full_name,
                        "can_decide": _can(user, "asset_terms", t.pk),
                    }
                    for t in terms
                ],
                "disposals": [
                    _disposal(d, user)
                    | {
                        "asset": d.asset.code,
                        "asset_id": d.asset_id,
                        "asset_name": d.asset.name,
                        "asset_class": d.asset.asset_class.name,
                        "cost": _m(d.asset.cost),
                        "book_value": _m(services.book_value(d.asset)),
                    }
                    for d in disposals
                ],
                "without_terms": missing,
                "can_send_all": services.can_manage(user),
            }
        )


class RateDecideView(_Decisions):
    def post(self, request, pk):
        found = get_object_or_404(AssetClassRate, pk=pk)
        try:
            services.decide_rate(
                request.user, found, str(request.data.get("action") or ""),
                str(request.data.get("reason") or ""),
            )  # fmt: skip
        except AssetError as error:
            return _error(error)
        return Response({"status": AssetClassRate.objects.get(pk=pk).status})


class TermsDecideView(_Decisions):
    def post(self, request, pk):
        found = get_object_or_404(
            AssetTerms.objects.filter(asset__in=services.visible(request.user)), pk=pk
        )
        try:
            services.decide_terms(
                request.user, found, str(request.data.get("action") or ""),
                str(request.data.get("reason") or ""),
            )  # fmt: skip
        except AssetError as error:
            return _error(error)
        return Response({"status": AssetTerms.objects.get(pk=pk).status})


class DisposalDecideView(_Decisions):
    """The Director approves a sale or scrapping (which posts it) or rejects it."""

    def post(self, request, pk):
        found = get_object_or_404(
            AssetDisposal.objects.filter(asset__in=services.visible(request.user)), pk=pk
        )
        try:
            services.decide_disposal(
                request.user, found, str(request.data.get("action") or ""),
                str(request.data.get("reason") or ""),
            )  # fmt: skip
        except AssetError as error:
            return _error(error)
        return Response({"status": AssetDisposal.objects.get(pk=pk).status})


class BalancesView(_Assets):
    """Fixed asset balances for a period, per asset and per class (from SAP's AR01).
    Accounting: View; the user's divisions. ?from=&to= (default: this calendar year to
    today); ?export=xlsx|pdf exports."""

    def get(self, request):
        from apps.core import exports
        from apps.core.exports import STRONG, Column

        from . import balances

        today = date.today()
        start = _day(request.query_params.get("from")) or today.replace(month=1, day=1)
        end = _day(request.query_params.get("to")) or today
        if start > end:
            return _error("The start date is after the end date.")
        data = balances.asset_balances(request.user, start, end)
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            money = [
                Column("cost_start", "Cost at start", "money"),
                Column("additions", "Additions", "money"),
                Column("disposals", "Disposals", "money"),
                Column("cost_end", "Cost at end", "money"),
                Column("dep_start", "Depreciation at start", "money"),
                Column("charge", "Charge for period", "money"),
                Column("dep_disposed", "On disposals", "money"),
                Column("dep_end", "Depreciation at end", "money"),
                Column("book_end", "Book value at end", "money"),
            ]
            columns = [
                Column("class", "Class", "text", 18),
                Column("code", "Asset", "text", 12),
                Column("name", "Name", "text", 28),
                Column("division", "Division", "text", 8),
                *money,
            ]
            rows = list(data["rows"])
            rows += [
                {"class": f"Total {c['class']}", **{k: c[k] for k in balances.KEYS}}
                | {STRONG: True}
                for c in data["classes"]
            ]
            return exports.response(
                fmt,
                title="Fixed asset balances",
                subtitle=f"{start:%d/%m/%Y} to {end:%d/%m/%Y}",
                columns=columns,
                rows=rows,
                filename="fixed-asset-balances",
                user=request.user,
                totals={"class": "Total", **data["totals"]},
            )

        def plain(row: dict) -> dict:
            return {k: (_m(v) if k in balances.KEYS else v) for k, v in row.items()}

        return Response(
            {
                "from": start,
                "to": end,
                "rows": [plain(r) for r in data["rows"]],
                "classes": [plain(c) for c in data["classes"]],
                "totals": plain(data["totals"]),
            }
        )
