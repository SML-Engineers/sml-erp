"""More financial statements API (owner, 25 Dec 2026): profit and loss with columns,
statement of changes in equity, general ledger summary and adjusted trial balance. All need
Financial reports: View; ?export=xlsx or pdf gives the same rows as the screen."""

from decimal import Decimal

from django.utils import timezone
from rest_framework.response import Response

from apps.core import exports
from apps.core.exports import STRONG, Column

from . import control_reports, statements
from .catalogue import TYPES
from .report_views import _date, _error, _money, _ref, _Report, _subtitle, division_of
from .services import AccountingError


def _period(params, default_from=None):
    today = timezone.localdate()
    date_to = _date(params.get("to"), "end date", today)
    date_from = _date(params.get("from"), "start date", default_from or date_to.replace(day=1))
    return date_from, date_to


def _export(request, fmt, *, title, subtitle, columns, rows, filename):
    return exports.response(
        fmt,
        title=title,
        subtitle=subtitle,
        columns=columns,
        rows=rows,
        filename=filename,
        user=request.user,
        totals=False,
    )


class ProfitAndLossColumnsView(_Report):
    """?from&to&columns=month|quarter|division|compare[&division=][&percent=1]"""

    def get(self, request):
        params = request.query_params
        how = params.get("columns", "month")
        try:
            date_from, date_to = _period(params)
            division = None if how == "division" else division_of(request)
            if how == "division":
                from apps.core.access import sees_all_divisions

                if not sees_all_divisions(request.user):
                    raise AccountingError("Profit and loss by division needs all divisions.")
            result = statements.profit_and_loss_columns(date_from, date_to, how, division)
        except AccountingError as error:
            return _error(error)
        percent = params.get("percent") == "1"
        fmt = (params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            columns = [Column("label", "Account", width=2.6)]
            for c in result["columns"]:
                columns.append(Column(c["key"], c["label"], "money"))
                if percent:
                    columns.append(Column(f"{c['key']}_pct", "% of income", width=0.6))
                if how == "compare" and c["key"] in ("before", "last_year"):
                    columns.append(Column(f"{c['key']}_change", "Change", "money"))
            rows = [
                {k: v for k, v in r.items() if not isinstance(v, dict)}
                | ({STRONG: True} if r["kind"] != "account" else {})
                for r in result["rows"]
            ]
            words = {
                "month": "by month",
                "quarter": "by quarter",
                "division": "by division",
                "compare": "compared with the period before and last year",
            }[how]
            return _export(
                request,
                fmt,
                title=f"Profit and loss {words}",
                subtitle=_subtitle(
                    f"{date_from:%d/%m/%Y} to {date_to:%d/%m/%Y}; income positive, costs negative",
                    division,
                ),
                columns=columns,
                rows=rows,
                filename=f"profit-and-loss-{how}-{date_to}",
            )
        return Response({"from": date_from, "to": date_to, "how": how} | result)


class EquityChangesView(_Report):
    """?from&to (default: the financial year to date). Company only."""

    def get(self, request):
        from apps.core.access import sees_all_divisions

        from .budgets import year_start_of

        params = request.query_params
        try:
            if not sees_all_divisions(request.user):
                raise AccountingError("The statement of changes in equity is for the company.")
            today = timezone.localdate()
            date_to = _date(params.get("to"), "end date", today)
            date_from = _date(params.get("from"), "start date", year_start_of(date_to))
            result = statements.equity_changes(date_from, date_to)
        except AccountingError as error:
            return _error(error)
        fmt = (params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            return _export(
                request,
                fmt,
                title="Statement of changes in equity",
                subtitle=_subtitle(f"{date_from:%d/%m/%Y} to {date_to:%d/%m/%Y}", None),
                columns=[
                    Column("label", "", width=2.6),
                    Column("opening", f"At {date_from:%d/%m/%Y}", "money"),
                    Column("profit", "Profit for the period", "money"),
                    Column("other", "Other changes", "money"),
                    Column("closing", f"At {date_to:%d/%m/%Y}", "money"),
                ],
                rows=[r | ({STRONG: True} if r["kind"] == "total" else {}) for r in result["rows"]],
                filename=f"changes-in-equity-{date_to}",
            )
        return Response({"from": date_from, "to": date_to} | result)


class LedgerSummaryView(_Report):
    """?from&to[&division=]: each account's opening, debits, credits and closing."""

    def get(self, request):
        params = request.query_params
        try:
            date_from, date_to = _period(params)
            division = division_of(request)
            rows = statements.ledger_summary(date_from, date_to, division)
        except AccountingError as error:
            return _error(error)
        out = [
            {
                "account": _ref(r["account"]),
                "opening": _money(r["opening"]),
                "debit": _money(r["debit"]),
                "credit": _money(r["credit"]),
                "closing": _money(r["closing"]),
            }
            for r in rows
        ]
        totals = {k: _money(sum((r[k] for r in rows), Decimal("0"))) for k in ("debit", "credit")}
        fmt = (params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            flat = [
                {
                    "number": r["account"]["number"],
                    "account": r["account"]["name"],
                    "type": r["account"]["account_type_label"],
                    **{k: r[k] for k in ("opening", "debit", "credit", "closing")},
                }
                for r in out
            ]
            flat.append({"account": "Total", STRONG: True, **totals})
            return _export(
                request,
                fmt,
                title="General ledger summary",
                subtitle=_subtitle(
                    f"{date_from:%d/%m/%Y} to {date_to:%d/%m/%Y}; balances debit positive",
                    division,
                ),
                columns=[
                    Column("number", "No.", width=0.6),
                    Column("account", "Account", width=2.4),
                    Column("type", "Type", width=1.2),
                    Column("opening", "Opening", "money"),
                    Column("debit", "Debits", "money"),
                    Column("credit", "Credits", "money"),
                    Column("closing", "Closing", "money"),
                ],
                rows=flat,
                filename=f"ledger-summary-{date_to}",
            )
        return Response({"from": date_from, "to": date_to, "rows": out, "totals": totals})


class AdjustedTrialBalanceView(_Report):
    """?from&to[&division=]: the trial balance before and after the manual journals of the
    period (QuickBooks' adjusted trial balance)."""

    def get(self, request):
        params = request.query_params
        try:
            date_from, date_to = _period(params)
            division = division_of(request)
            rows = statements.adjusted_trial_balance(date_from, date_to, division)
        except AccountingError as error:
            return _error(error)
        keys = ("before_debit", "before_credit", "adjust_debit", "adjust_credit", "debit", "credit")
        out = [{"account": _ref(r["account"]), **{k: _money(r[k]) for k in keys}} for r in rows]
        totals = {k: _money(sum((r[k] for r in rows), Decimal("0"))) for k in keys}
        fmt = (params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            flat = [
                {
                    "number": r["account"]["number"],
                    "account": r["account"]["name"],
                    "type": TYPES[r["account"]["account_type"]][0],
                    **{k: r[k] for k in keys},
                }
                for r in out
            ]
            flat.append({"account": "Total", STRONG: True, **totals})
            return _export(
                request,
                fmt,
                title="Adjusted trial balance",
                subtitle=_subtitle(
                    f"At {date_to:%d/%m/%Y}; adjustments = manual journals dated "
                    f"{date_from:%d/%m/%Y} to {date_to:%d/%m/%Y}",
                    division,
                ),
                columns=[
                    Column("number", "No.", width=0.6),
                    Column("account", "Account", width=2.2),
                    Column("before_debit", "Unadjusted Dr", "money"),
                    Column("before_credit", "Unadjusted Cr", "money"),
                    Column("adjust_debit", "Adjustments Dr", "money"),
                    Column("adjust_credit", "Adjustments Cr", "money"),
                    Column("debit", "Adjusted Dr", "money"),
                    Column("credit", "Adjusted Cr", "money"),
                ],
                rows=flat,
                filename=f"adjusted-trial-balance-{date_to}",
            )
        return Response({"from": date_from, "to": date_to, "rows": out, "totals": totals})


class _Packs(_Report):
    """Report packs: anyone with Financial reports: View makes their own; each report in a
    pack is still checked against each recipient's access when it is sent."""


def _pack_people_and_catalogue():
    from apps.accounting import report_packs
    from apps.accounting.report_builder import RELATIVE
    from apps.accounting.report_schedules import people
    from apps.core import document_email

    return {
        "reports": report_packs.catalogue(),
        "periods": [{"key": k, "label": v} for k, v in RELATIVE.items()],
        "people": people(),
        # Packs wait while the mailbox is not set up (round 10): the page says so.
        "mailbox_ready": document_email.account_for("report").is_ready,
    }


class PackListView(_Packs):
    access_write_level = "view"

    def get(self, request):
        from . import report_packs

        return Response(
            {"packs": [report_packs.as_dict(p) for p in report_packs.mine(request.user)]}
            | _pack_people_and_catalogue()
        )

    def post(self, request):
        from . import report_packs
        from .report_builder import ReportError

        try:
            pack = report_packs.save(request.user, None, request.data)
        except ReportError as error:
            return _error(error)
        return Response(report_packs.as_dict(pack), status=201)


class PackDetailView(_Packs):
    access_write_level = "view"

    def put(self, request, pk):
        from django.shortcuts import get_object_or_404

        from . import report_packs
        from .report_builder import ReportError

        pack = get_object_or_404(report_packs.mine(request.user), pk=pk)
        try:
            pack = report_packs.save(request.user, pack, request.data)
        except ReportError as error:
            return _error(error)
        return Response(report_packs.as_dict(pack))

    def delete(self, request, pk):
        from django.shortcuts import get_object_or_404

        from . import report_packs

        report_packs.delete(request.user, get_object_or_404(report_packs.mine(request.user), pk=pk))
        return Response(status=204)


# --- Control reports (owner, 25 Dec 2026) ------------------------------------------------


def _company_only(request):
    from apps.core.access import sees_all_divisions

    if not sees_all_divisions(request.user):
        raise AccountingError("This report covers the whole company and needs all divisions.")


def _year_start():
    from .budgets import year_start_of

    return year_start_of(timezone.localdate())


def _when(value) -> str:
    return timezone.localtime(value).strftime("%d/%m/%Y %H:%M") if value else ""


class ClosedMonthExceptionsView(_Report):
    """?from&to: entries posted into a month after it had been closed."""

    def get(self, request):
        try:
            _company_only(request)
            date_from, date_to = _period(request.query_params, _year_start())
            found = control_reports.closed_month_exceptions(date_from, date_to)
        except AccountingError as error:
            return _error(error)
        rows = [
            {
                "entry": {"id": r["entry"].pk, "number": r["entry"].number},
                "entry_date": r["entry"].entry_date,
                "narration": r["entry"].narration,
                "source_type": r["entry"].source_type,
                "posted_by": r["entry"].posted_by.full_name if r["entry"].posted_by_id else "",
                "posted_at": r["entry"].posted_at,
                "first_closed": r["first_closed"],
                "amount": _money(r["amount"]),
            }
            for r in found
        ]
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            flat = [
                {
                    **r,
                    "entry": r["entry"]["number"],
                    "posted_at": _when(r["posted_at"]),
                    "first_closed": _when(r["first_closed"]),
                }
                for r in rows
            ]
            return _export(
                request,
                fmt,
                title="Entries posted into closed months",
                subtitle=_subtitle(f"{date_from:%d/%m/%Y} to {date_to:%d/%m/%Y}", None),
                columns=[
                    Column("entry", "Entry"),
                    Column("entry_date", "Dated", kind="date"),
                    Column("narration", "Narration", width=2.4),
                    Column("posted_by", "Posted by"),
                    Column("posted_at", "Posted at"),
                    Column("first_closed", "Month first closed"),
                    Column("amount", "Amount", kind="money"),
                ],
                rows=flat,
                filename="closed-month-exceptions",
            )
        return Response({"from": date_from, "to": date_to, "rows": rows})


class VoidedDeletedView(_Report):
    """?from&to: documents cancelled, rejected, reversed or returned, and drafts deleted.
    Needs Audit logs: View, since it reads the audit log."""

    access_area = "audit_logs"

    def get(self, request):
        try:
            date_from, date_to = _period(request.query_params)
            rows = control_reports.voided_and_deleted(date_from, date_to)
        except AccountingError as error:
            return _error(error)
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            flat = [{**r, "when": _when(r["when"])} for r in rows]
            return _export(
                request,
                fmt,
                title="Cancelled and deleted documents",
                subtitle=_subtitle(f"{date_from:%d/%m/%Y} to {date_to:%d/%m/%Y}", None),
                columns=[
                    Column("when", "When"),
                    Column("what", "What happened"),
                    Column("kind", "Kind"),
                    Column("document", "Document", width=2),
                    Column("by", "By"),
                    Column("reason", "Reason", width=2.4),
                ],
                rows=flat,
                filename="cancelled-deleted",
            )
        return Response({"from": date_from, "to": date_to, "rows": rows})


class VatExceptionsView(_Report):
    """?from&to: invoice lines with no tax code."""

    def get(self, request):
        try:
            _company_only(request)
            date_from, date_to = _period(request.query_params)
            found = control_reports.vat_exceptions(date_from, date_to)
        except AccountingError as error:
            return _error(error)
        rows = [{**r, "amount": _money(r["amount"])} for r in found]
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            return _export(
                request,
                fmt,
                title="Invoice lines with no tax code",
                subtitle=_subtitle(f"{date_from:%d/%m/%Y} to {date_to:%d/%m/%Y}", None),
                columns=[
                    Column("date", "Date", kind="date"),
                    Column("document", "Document"),
                    Column("party", "Customer or supplier", width=2),
                    Column("problem", "Problem", width=2),
                    Column("amount", "Amount", kind="money"),
                ],
                rows=rows,
                filename="vat-exceptions",
            )
        return Response({"from": date_from, "to": date_to, "rows": rows})


class ExchangeGainsView(_Report):
    """?from&to: realised and unrealised exchange gains and losses (gains positive)."""

    def get(self, request):
        try:
            _company_only(request)
            date_from, date_to = _period(request.query_params, _year_start())
            found = control_reports.exchange_gains(date_from, date_to)
        except AccountingError as error:
            return _error(error)
        sections = []
        for key in ("realised", "unrealised"):
            part = found[key]
            sections.append(
                {
                    "key": key,
                    "title": part["title"],
                    "rows": [{**r, "amount": _money(r["amount"])} for r in part["rows"]],
                    "total": _money(part["total"]),
                }
            )
        total = _money(found["realised"]["total"] + found["unrealised"]["total"])
        fmt = (request.query_params.get("export") or "").lower()
        if fmt in exports.FORMATS:
            flat = []
            for s in sections:
                flat.append({"narration": s["title"], STRONG: True})
                for r in s["rows"]:
                    flat.append({**r, "entry": r["entry"]["number"]})
                flat.append({"narration": f"Total {s['title'].lower()}", "amount": s["total"]})
            flat.append({"narration": "Net exchange gain (loss)", "amount": total, STRONG: True})
            return _export(
                request,
                fmt,
                title="Exchange gains and losses",
                subtitle=_subtitle(
                    f"{date_from:%d/%m/%Y} to {date_to:%d/%m/%Y}; gains positive", None
                ),
                columns=[
                    Column("date", "Date", kind="date"),
                    Column("entry", "Entry"),
                    Column("narration", "Narration", width=2.4),
                    Column("party", "Customer or supplier", width=1.6),
                    Column("division", "Division"),
                    Column("amount", "Gain (loss)", kind="money"),
                ],
                rows=flat,
                filename="exchange-gains",
            )
        return Response({"from": date_from, "to": date_to, "sections": sections, "total": total})
